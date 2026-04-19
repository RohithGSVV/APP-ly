"""
agents/apply_agent.py — The main actor. Opens a browser, reads each form
page with an LLM, and fills it intelligently using the candidate's profile.

Key design: The LLM sees the form HTML → returns structured fill instructions
→ Playwright executes them. No hardcoded selectors.
"""
import json
import time
import logging
import asyncio
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from playwright.async_api import async_playwright, Page, TimeoutError as PWTimeout
import database as db
import llm_client as llm
from config import (
    MAX_APPLICATIONS_PER_DAY, APPLY_DELAY_SECONDS,
    FORM_FILL_TIMEOUT_SECONDS, MAX_FORM_PAGES, RESUME_PDF_PATH
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("apply")

# Load candidate profile once
with open("profile/profile.json") as f:
    PROFILE = json.load(f)

PROFILE_SUMMARY = json.dumps(PROFILE, indent=2)


# ── LLM prompts ───────────────────────────────────────────────────────────────

FORM_ANALYSIS_SYSTEM = """You are an expert job application assistant.
You analyze HTML job application forms and decide exactly what to fill into each field,
using the provided candidate profile.

Return ONLY a JSON array of fill instructions. Each instruction is one of:

{"action": "fill", "selector": "CSS or label text", "value": "text to type"}
{"action": "select", "selector": "CSS or label text", "value": "option value or text"}
{"action": "click", "selector": "CSS or label text"}
{"action": "upload", "selector": "CSS or label text", "file": "resume"}
{"action": "skip", "reason": "field not required / not applicable"}

For checkboxes asking yes/no: use {"action": "click", "selector": "..."} for yes.

Rules:
- For selectors, prefer aria-label, placeholder, or id attributes.
- For dropdowns, return the visible option text as the value.
- For open text fields, write genuine, professional answers from the profile.
- If the form asks for a cover letter, write a tailored 3-paragraph version.
- If a field is unclear or optional, skip it.
- NEVER invent information not in the profile (e.g., fake references).
- Return ONLY the JSON array. No markdown, no explanation.
"""

NEXT_STEP_SYSTEM = """Given the current state of a job application page, decide what to do next.
Return ONLY JSON:
{
  "action": "continue" | "submit" | "done" | "error" | "captcha",
  "submit_selector": "CSS selector of the submit/next button if action is submit/continue",
  "reason": "brief explanation"
}
- "continue": there are more pages to fill
- "submit": this is the final page, ready to submit
- "done": application is confirmed complete
- "error": unrecoverable error on page
- "captcha": captcha detected, cannot proceed automatically
"""


# ── Form filling ──────────────────────────────────────────────────────────────

async def get_form_html(page: Page) -> str:
    """Extract simplified form HTML — just inputs, labels, selects, textareas."""
    return await page.evaluate("""
        () => {
            const els = document.querySelectorAll(
                'input, select, textarea, label, button[type="submit"], [role="combobox"]'
            );
            let html = '';
            for (const el of els) {
                const tag = el.tagName.toLowerCase();
                const attrs = ['id','name','type','placeholder','aria-label',
                               'aria-required','required','value','class'].map(a =>
                    el.getAttribute(a) ? `${a}="${el.getAttribute(a)}"` : ''
                ).filter(Boolean).join(' ');
                if (tag === 'select') {
                    const opts = [...el.options].map(o => `<option value="${o.value}">${o.text}</option>`).join('');
                    html += `<select ${attrs}>${opts}</select>\\n`;
                } else if (tag === 'label') {
                    html += `<label for="${el.getAttribute('for') || ''}">${el.innerText.trim()}</label>\\n`;
                } else {
                    html += `<${tag} ${attrs}></${tag}>\\n`;
                }
            }
            return html.substring(0, 8000);  // cap to avoid huge context
        }
    """)


async def execute_fill_instructions(page: Page, instructions: list) -> int:
    """Execute a list of fill instructions on the page. Returns count of successes."""
    successes = 0
    for instr in instructions:
        action = instr.get("action")
        selector = instr.get("selector", "")
        value = instr.get("value", "")

        if action == "skip":
            continue

        try:
            # Try to find the element — first by CSS, then by label text
            element = None

            # Try CSS selector
            try:
                if selector:
                    element = await page.wait_for_selector(selector, timeout=3000)
            except Exception:
                pass

            # Fallback: find by placeholder or aria-label or label text
            if not element and selector:
                for strat in [
                    f'[placeholder*="{selector}" i]',
                    f'[aria-label*="{selector}" i]',
                    f'[name*="{selector}" i]',
                ]:
                    try:
                        element = await page.wait_for_selector(strat, timeout=1500)
                        if element:
                            break
                    except Exception:
                        pass

            if not element:
                logger.debug(f"[Apply] Could not find: {selector}")
                continue

            if action == "fill":
                await element.click()
                await element.fill("")
                await element.type(str(value), delay=30)
                successes += 1

            elif action == "select":
                try:
                    await element.select_option(label=str(value))
                except Exception:
                    await element.select_option(value=str(value))
                successes += 1

            elif action == "click":
                await element.click()
                successes += 1

            elif action == "upload":
                if instr.get("file") == "resume" and os.path.exists(RESUME_PDF_PATH):
                    await element.set_input_files(RESUME_PDF_PATH)
                    successes += 1

            await asyncio.sleep(0.3)

        except Exception as e:
            logger.debug(f"[Apply] Instruction failed ({action} {selector}): {e}")

    return successes


async def decide_next_step(page: Page, job: dict) -> dict:
    """Ask the LLM what to do after filling the current page."""
    page_text = await page.evaluate("() => document.body.innerText.substring(0, 3000)")
    url = page.url

    prompt = f"""
Current page URL: {url}
Page text (first 3000 chars):
{page_text}

Job being applied to: {job.get('title')} at {job.get('company')}

What should happen next?
"""
    try:
        return llm.chat_json(
            [{"role": "user", "content": prompt}],
            system=NEXT_STEP_SYSTEM,
            max_tokens=200,
        )
    except Exception:
        return {"action": "continue", "submit_selector": "button[type=submit]",
                "reason": "fallback"}


# ── Main application flow ─────────────────────────────────────────────────────

async def apply_to_job(page: Page, job: dict) -> tuple[bool, str]:
    """
    Navigate to a job and attempt to apply.
    Returns (success, notes).
    """
    logger.info(f"[Apply] Starting: {job['title']} @ {job['company']}")
    logger.info(f"[Apply] URL: {job['url']}")

    try:
        await page.goto(job["url"], wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2)

        for page_num in range(1, MAX_FORM_PAGES + 1):
            logger.info(f"[Apply] Processing form page {page_num}...")

            # Get simplified form HTML
            form_html = await get_form_html(page)
            current_url = page.url

            if not form_html.strip():
                logger.info("[Apply] No form found on page, checking status...")
                decision = await decide_next_step(page, job)
                if decision.get("action") in ("done", "submit"):
                    break
                await asyncio.sleep(3)
                continue

            # Ask LLM to analyze the form and generate fill instructions
            prompt = f"""
Job: {job.get('title')} at {job.get('company')} ({job.get('location')})
Page URL: {current_url}

CANDIDATE PROFILE:
{PROFILE_SUMMARY}

FORM HTML (simplified):
{form_html}

Generate fill instructions for every field on this form.
"""
            instructions = llm.chat_json(
                [{"role": "user", "content": prompt}],
                system=FORM_ANALYSIS_SYSTEM,
                max_tokens=2000,
            )

            if not isinstance(instructions, list):
                instructions = instructions.get("instructions", [])

            n_filled = await execute_fill_instructions(page, instructions)
            logger.info(f"[Apply] Filled {n_filled} fields on page {page_num}")

            await asyncio.sleep(1)

            # Decide next action
            decision = await decide_next_step(page, job)
            action = decision.get("action", "continue")

            if action == "done":
                return True, "Application confirmed complete"

            elif action == "captcha":
                return False, "CAPTCHA encountered — cannot proceed automatically"

            elif action == "error":
                return False, f"Page error: {decision.get('reason', 'unknown')}"

            elif action in ("submit", "continue"):
                btn_selector = decision.get("submit_selector", "button[type=submit]")
                try:
                    btn = await page.wait_for_selector(btn_selector, timeout=5000)
                    if btn:
                        await btn.scroll_into_view_if_needed()
                        await asyncio.sleep(0.5)
                        await btn.click()
                        await page.wait_for_load_state("domcontentloaded", timeout=15000)
                        await asyncio.sleep(2)
                        if action == "submit":
                            # Wait for confirmation
                            await asyncio.sleep(3)
                            return True, f"Submitted after {page_num} pages"
                except PWTimeout:
                    return False, "Submit button not found or click timed out"

        return False, f"Exceeded max form pages ({MAX_FORM_PAGES})"

    except PWTimeout:
        return False, "Page load timeout"
    except Exception as e:
        return False, f"Unexpected error: {str(e)[:200]}"


# ── Agent loop ────────────────────────────────────────────────────────────────

async def run_forever():
    db.init_db()
    logger.info("[Apply] Starting apply agent with Playwright...")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,           # set to False for debugging
            args=["--no-sandbox", "--disable-setuid-sandbox"],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )

        while True:
            try:
                # Check daily cap
                applied_today = db.applied_today_count()
                if applied_today >= MAX_APPLICATIONS_PER_DAY:
                    logger.info(f"[Apply] Daily cap reached ({applied_today}). Waiting...")
                    await asyncio.sleep(3600)
                    continue

                # Get next approved job
                job = db.get_next_to_apply()
                if not job:
                    logger.info("[Apply] No approved jobs in queue. Waiting...")
                    await asyncio.sleep(30)
                    continue

                # Mark as in-progress
                db.set_status(job["id"], "applying")

                page = await context.new_page()
                try:
                    success, notes = await apply_to_job(page, job)
                    if success:
                        db.set_status(job["id"], "applied", notes=notes)
                        logger.info(f"[Apply] ✓ Applied: {job['title']} @ {job['company']}")
                    else:
                        db.set_status(job["id"], "failed", error=notes)
                        logger.warning(f"[Apply] ✗ Failed: {job['title']} — {notes}")
                finally:
                    await page.close()

                await asyncio.sleep(APPLY_DELAY_SECONDS)

            except Exception as e:
                logger.error(f"[Apply] Outer error: {e}")
                await asyncio.sleep(10)


if __name__ == "__main__":
    asyncio.run(run_forever())
