"""
agents/scraper_agent.py — Discovers job listings and adds them to the queue.

Runs on a schedule (SCRAPE_INTERVAL_MINUTES). Uses lightweight HTTP scraping
for Indeed/LinkedIn search pages. No LLM needed here — just fast scraping.
"""
import time
import logging
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlencode, quote_plus
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database as db
from config import (
    JOB_SEARCH_QUERIES, JOB_LOCATIONS, SCRAPE_INTERVAL_MINUTES,
    MAX_JOBS_PER_SCRAPE, JOB_BOARDS
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scraper")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


# ── Indeed ────────────────────────────────────────────────────────────────────

def scrape_indeed(query: str, location: str) -> list[dict]:
    jobs = []
    params = {"q": query, "l": location, "sort": "date", "fromage": "1"}
    url = f"https://www.indeed.com/jobs?{urlencode(params)}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select("div.job_seen_beacon")
        logger.info(f"[Indeed] {len(cards)} cards for '{query}' in '{location}'")

        for card in cards[:MAX_JOBS_PER_SCRAPE]:
            try:
                title_el = card.select_one("h2.jobTitle a")
                company_el = card.select_one("[data-testid='company-name']")
                location_el = card.select_one("[data-testid='text-location']")
                salary_el = card.select_one("[data-testid='attribute_snippet_testid']")

                if not title_el:
                    continue

                job_id = title_el.get("data-jk") or title_el.get("href", "")
                job_url = f"https://www.indeed.com/viewjob?jk={job_id}" if job_id else None
                if not job_url:
                    continue

                salary_min, salary_max = parse_salary(salary_el.text if salary_el else "")

                jobs.append({
                    "url": job_url,
                    "title": title_el.text.strip(),
                    "company": company_el.text.strip() if company_el else "Unknown",
                    "location": location_el.text.strip() if location_el else location,
                    "salary_min": salary_min,
                    "salary_max": salary_max,
                    "source": "indeed",
                })
            except Exception as e:
                logger.warning(f"[Indeed] Card parse error: {e}")

    except Exception as e:
        logger.error(f"[Indeed] Scrape failed: {e}")

    return jobs


# ── LinkedIn ──────────────────────────────────────────────────────────────────

def scrape_linkedin(query: str, location: str) -> list[dict]:
    """
    LinkedIn public job search — no login required for basic listings.
    For production, consider using the LinkedIn Jobs API or a scraping proxy.
    """
    jobs = []
    params = {
        "keywords": query,
        "location": location,
        "f_TPR": "r86400",   # last 24 hours
        "sortBy": "DD",
    }
    url = f"https://www.linkedin.com/jobs/search/?{urlencode(params)}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select("div.base-card")
        logger.info(f"[LinkedIn] {len(cards)} cards for '{query}' in '{location}'")

        for card in cards[:MAX_JOBS_PER_SCRAPE]:
            try:
                title_el = card.select_one("h3.base-search-card__title")
                company_el = card.select_one("h4.base-search-card__subtitle")
                location_el = card.select_one("span.job-search-card__location")
                link_el = card.select_one("a.base-card__full-link")

                if not title_el or not link_el:
                    continue

                jobs.append({
                    "url": link_el["href"].split("?")[0],
                    "title": title_el.text.strip(),
                    "company": company_el.text.strip() if company_el else "Unknown",
                    "location": location_el.text.strip() if location_el else location,
                    "salary_min": None,
                    "salary_max": None,
                    "source": "linkedin",
                })
            except Exception as e:
                logger.warning(f"[LinkedIn] Card parse error: {e}")

    except Exception as e:
        logger.error(f"[LinkedIn] Scrape failed: {e}")

    return jobs


# ── Helpers ───────────────────────────────────────────────────────────────────

def parse_salary(text: str) -> tuple[int | None, int | None]:
    """Extract min/max salary from strings like '$120,000 - $150,000 a year'."""
    nums = re.findall(r"\$?([\d,]+)k?", text.lower())
    nums = [int(n.replace(",", "")) * (1000 if "k" in text.lower() else 1)
            for n in nums if n]
    if len(nums) >= 2:
        return min(nums), max(nums)
    elif len(nums) == 1:
        return nums[0], None
    return None, None


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_once():
    total_new = 0
    all_jobs = []

    for query in JOB_SEARCH_QUERIES:
        for location in JOB_LOCATIONS:
            if JOB_BOARDS.get("indeed"):
                all_jobs.extend(scrape_indeed(query, location))
                time.sleep(2)
            if JOB_BOARDS.get("linkedin"):
                all_jobs.extend(scrape_linkedin(query, location))
                time.sleep(2)

    for job in all_jobs:
        if db.url_exists(job["url"]):
            continue
        added = db.upsert_job(
            url=job["url"],
            title=job["title"],
            company=job["company"],
            location=job["location"],
            salary_min=job.get("salary_min"),
            salary_max=job.get("salary_max"),
            source=job["source"],
        )
        if added:
            total_new += 1
            logger.info(f"[Scraper] New: {job['title']} @ {job['company']}")

    logger.info(f"[Scraper] Run complete. {total_new} new jobs added.")
    return total_new


def run_forever():
    db.init_db()
    logger.info(f"[Scraper] Starting. Interval: {SCRAPE_INTERVAL_MINUTES} min.")
    while True:
        try:
            run_once()
        except Exception as e:
            logger.error(f"[Scraper] Unexpected error: {e}")
        time.sleep(SCRAPE_INTERVAL_MINUTES * 60)


if __name__ == "__main__":
    run_forever()
