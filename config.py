import os

# ── OpenRouter (free tier) ────────────────────────────────────────────────────
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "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")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Rotate across free models so you don't hit the 200 req/day limit per model.
# All of these are $0 on OpenRouter (append :free to the model ID).
FREE_MODELS = [
    "meta-llama/llama-3.3-70b-instruct:free",   # best general reasoning
    "deepseek/deepseek-r1:free",                  # strong at structured tasks
    "google/gemma-3-27b-it:free",                 # good at form understanding
    "qwen/qwen-2.5-72b-instruct:free",            # solid multilingual/forms
]

# ── Job search targets ────────────────────────────────────────────────────────
JOB_SEARCH_QUERIES = [
    "senior software engineer",
    "python engineer",
    "full stack engineer",
]

JOB_LOCATIONS = ["San Francisco, CA", "Remote"]

# Only apply if title contains one of these (case-insensitive)
TITLE_WHITELIST = [
    "software engineer",
    "backend engineer",
    "full stack",
    "python engineer",
    "senior engineer",
]

# Skip if title contains any of these
TITLE_BLACKLIST = [
    "principal",
    "staff",
    "director",
    "manager",
    "intern",
    "junior",
]

# Skip if salary (if listed) is below this
MIN_SALARY = 120000

# ── Scraper settings ──────────────────────────────────────────────────────────
SCRAPE_INTERVAL_MINUTES = 45      # how often the scraper runs
MAX_JOBS_PER_SCRAPE = 20          # cap per run to avoid spamming

# Job boards to scrape (add/remove as needed)
JOB_BOARDS = {
    "linkedin": True,
    "indeed": True,
    "greenhouse": True,   # scrapes greenhouse.io hosted jobs
    "lever": True,        # scrapes lever.co hosted jobs
}

# ── Apply agent settings ──────────────────────────────────────────────────────
MAX_APPLICATIONS_PER_DAY = 30
APPLY_DELAY_SECONDS = 15          # wait between applications (be polite)
FORM_FILL_TIMEOUT_SECONDS = 60    # max time to fill one form page
MAX_FORM_PAGES = 8                # bail if application has more pages than this

# Require human review before applying to these companies (exact match)
REQUIRE_HUMAN_REVIEW = [
    "Google",
    "Meta",
    "Apple",
    "Amazon",
]

# ── Notifications ─────────────────────────────────────────────────────────────
NOTIFY_EMAIL = os.getenv("NOTIFY_EMAIL", "you@email.com")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = 587
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")

# ── Paths ─────────────────────────────────────────────────────────────────────
DB_PATH = "jobs.db"
RESUME_PDF_PATH = "profile/resume.pdf"
LOG_PATH = "logs/autoapply.log"
