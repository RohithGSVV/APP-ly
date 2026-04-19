"""
agents/filter_agent.py — Decides which scraped jobs are worth applying to.

Uses a small LLM call to score each job against your profile.
Runs continuously, processing 'new' jobs from the queue.
"""
import time
import logging
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database as db
import llm_client as llm
from config import TITLE_WHITELIST, TITLE_BLACKLIST, MIN_SALARY, REQUIRE_HUMAN_REVIEW

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("filter")


FILTER_SYSTEM = """You are a job application filter. Given a job listing and a candidate profile,
decide if the candidate should apply. Return ONLY valid JSON, no markdown.

Return:
{
  "approved": true or false,
  "confidence": 0.0 to 1.0,
  "reason": "brief explanation",
  "match_score": 0 to 10,
  "flag_for_review": true or false
}

Approve if:
- Title is a good match for the candidate's experience level
- Location matches (or remote)
- Salary (if listed) meets minimum expectation
- No obvious mismatches (e.g. intern role for senior candidate)

flag_for_review if it's a dream company / unusually high salary / requires careful cover letter.
"""


def fast_filter(job: dict) -> tuple[bool, str]:
    """
    Quick rule-based filter before spending an LLM call.
    Returns (approved, reason).
    """
    title = (job.get("title") or "").lower()

    # Blacklist check
    for kw in TITLE_BLACKLIST:
        if kw.lower() in title:
            return False, f"Title contains blacklisted keyword: '{kw}'"

    # Whitelist check
    if TITLE_WHITELIST:
        if not any(kw.lower() in title for kw in TITLE_WHITELIST):
            return False, "Title doesn't match any whitelist keyword"

    # Salary check
    salary_min = job.get("salary_min")
    if salary_min and salary_min < MIN_SALARY:
        return False, f"Salary {salary_min} below minimum {MIN_SALARY}"

    return True, "Passed fast filter"


def llm_filter(job: dict) -> dict:
    """Use LLM to make a nuanced decision about a job."""
    prompt = f"""
Job listing:
Title: {job.get('title')}
Company: {job.get('company')}
Location: {job.get('location')}
Salary: {job.get('salary_min')} - {job.get('salary_max')}
URL: {job.get('url')}

Candidate: 4 years experience, Python/React/AWS full-stack engineer, 
targeting $130k-$160k, open to remote or San Francisco.

Should the candidate apply?
"""
    try:
        result = llm.chat_json(
            [{"role": "user", "content": prompt}],
            system=FILTER_SYSTEM,
            max_tokens=300,
        )
        return result
    except Exception as e:
        logger.warning(f"[Filter] LLM filter failed, defaulting to approve: {e}")
        return {"approved": True, "reason": "LLM unavailable, defaulting to approve",
                "flag_for_review": False}


def process_new_jobs():
    new_jobs = db.get_jobs_by_status("new", limit=20)
    if not new_jobs:
        return 0

    processed = 0
    for job in new_jobs:
        try:
            # Step 1: fast rule-based check (free)
            passed, reason = fast_filter(job)
            if not passed:
                db.set_filter_result(job["id"], False, reason)
                logger.info(f"[Filter] SKIP (fast): {job['title']} — {reason}")
                processed += 1
                continue

            # Step 2: LLM check
            result = llm_filter(job)
            approved = result.get("approved", True)
            reason = result.get("reason", "")
            flag = result.get("flag_for_review", False)

            # Force review for special companies
            company = (job.get("company") or "").strip()
            if any(c.lower() in company.lower() for c in REQUIRE_HUMAN_REVIEW):
                flag = True
                approved = False
                reason = f"{company} requires human review before applying"

            if flag and approved:
                db.set_status(job["id"], "review_needed", notes=reason)
                logger.info(f"[Filter] REVIEW: {job['title']} @ {company}")
            elif approved:
                db.set_filter_result(job["id"], True, reason)
                logger.info(f"[Filter] APPROVE: {job['title']} @ {company} (score: {result.get('match_score')})")
            else:
                db.set_filter_result(job["id"], False, reason)
                logger.info(f"[Filter] SKIP (LLM): {job['title']} — {reason}")

            processed += 1
            time.sleep(1)  # be gentle on the LLM API

        except Exception as e:
            logger.error(f"[Filter] Error processing job {job['id']}: {e}")

    return processed


def run_forever():
    logger.info("[Filter] Starting filter agent...")
    while True:
        try:
            n = process_new_jobs()
            if n == 0:
                time.sleep(30)   # no new jobs, wait before checking again
        except Exception as e:
            logger.error(f"[Filter] Unexpected error: {e}")
            time.sleep(10)


if __name__ == "__main__":
    run_forever()
