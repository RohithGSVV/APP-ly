# Job AutoApply — Project Plan & Context


---

## What This Is

A multi-agent automation system that runs 24/7 on a cloud VM and:
1. Scrapes job listings from LinkedIn, Indeed, Greenhouse, and Lever
2. Filters them intelligently using free LLMs
3. Opens a real browser and applies — with an LLM reading each form page and filling it dynamically (no hardcoded selectors)
4. Logs everything and emails you a daily summary

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────┐
│                        Cloud VM                              │
│                                                              │
│  scraper_agent  ──writes──▶  SQLite DB (jobs.db)            │
│                                   │                          │
│  filter_agent   ──reads/updates──▶│                          │
│                                   │                          │
│  apply_agent    ──reads/updates──▶│                          │
│       │                                                      │
│       ▼                                                      │
│  Playwright (headless Chromium browser)                      │
│       │                                                      │
│       ▼                                                      │
│  OpenRouter API (free LLMs) ──fills forms──▶ Job sites      │
│                                                              │
│  notifier_agent ──sends──▶ Email summary (daily)            │
│                                                              │
│  orchestrator.py — launches + restarts all agents            │
└──────────────────────────────────────────────────────────────┘
```

---

## Agent Breakdown

### 1. Scraper Agent (`agents/scraper_agent.py`)
- **Role**: Discovers new job listings
- **Runs**: Every 45 minutes (configurable in `config.py`)
- **Sources**: LinkedIn public search, Indeed
- **Does NOT need LLM** — pure HTTP scraping with BeautifulSoup
- **Output**: Inserts new jobs into SQLite with status `new`
- **Cost**: $0

### 2. Filter Agent (`agents/filter_agent.py`)
- **Role**: Decides which jobs are worth applying to
- **Runs**: Continuously, processes `new` jobs
- **Step 1 (free)**: Fast rule-based check — title whitelist/blacklist, salary floor
- **Step 2 (LLM)**: Nuanced scoring — experience match, location, seniority fit
- **Output**: Sets job status to `approved`, `skipped`, or `review_needed`
- **LLM calls**: ~1 per job (cheap — short prompt)

### 3. Apply Agent (`agents/apply_agent.py`) ← THE CORE
- **Role**: Actually applies to jobs
- **Runs**: Continuously, processes `approved` jobs
- **How it works**:
  1. Opens Playwright browser, navigates to job URL
  2. Extracts simplified form HTML (inputs, selects, textareas, labels)
  3. Sends form HTML + candidate profile to LLM
  4. LLM returns structured fill instructions (JSON array)
  5. Playwright executes: fill text, select dropdowns, upload resume, click checkboxes
  6. LLM decides what button to click next (Next / Submit)
  7. Repeats for each form page until confirmation or error
- **LLM calls**: ~3 per application (form analysis × pages + next-step decision)
- **Output**: Sets status to `applied`, `failed`, or `captcha`

### 4. Notifier Agent (`agents/notifier_agent.py`)
- **Role**: Sends daily email summary at 8pm
- **Content**: Stats, recently applied jobs, failures, jobs needing review
- **Requires**: SMTP config (Gmail app password works)

### 5. Orchestrator (`orchestrator.py`)
- **Role**: Launches all 4 agents as subprocesses, restarts crashed ones
- **Commands**:
  ```bash
  python orchestrator.py          # start everything
  python orchestrator.py status   # view queue stats
  python orchestrator.py export   # export jobs.db to CSV
  ```

---

## Free LLM Strategy (OpenRouter)

**The free models used (all $0/token):**
| Model ID | Strength | Context |
|---|---|---|
| `meta-llama/llama-3.3-70b-instruct:free` | Best general reasoning, fastest | 128K |
| `deepseek/deepseek-r1:free` | Strong structured output | 64K |
| `google/gemma-3-27b-it:free` | Good at form understanding | 128K |
| `qwen/qwen-2.5-72b-instruct:free` | Solid, good fallback | 128K |

**Rate limits**: 20 req/min, **200 req/day per model**
**Strategy**: `llm_client.py` rotates through all 4 models automatically on rate limit (429) errors
**Effective capacity**: ~800 free LLM calls/day across all models
**At ~3 calls/application**: ~250 applications/day theoretical max (daily cap set to 30 in config)

**Model recommendation by agent**:
- Filter agent → any model (short prompts, fast)
- Apply agent → prefer `llama-3.3-70b` (fastest, best instruction following)
- Cover letter → `deepseek-r1` (best writing quality)

---

## Cost Breakdown

| Item | Cost |
|---|---|
| OpenRouter LLMs | **$0** (free tier) |
| DigitalOcean 1GB VM | ~$6/month |
| CAPTCHA solving (2captcha) | ~$3/1000 solves (optional) |
| Residential proxy (optional) | $15-50/month |
| **Testing phase total** | **~$6/month** |

---

## Key Files

```
job-autoapply/
├── orchestrator.py          # entry point — run this
├── config.py                # all settings — edit this first
├── database.py              # SQLite queue management
├── llm_client.py            # OpenRouter client with model rotation
├── requirements.txt
├── README.md
├── profile/
│   ├── profile.json         # your info — edit this with real data
│   └── resume.pdf           # your resume (add this manually)
├── agents/
│   ├── scraper_agent.py
│   ├── filter_agent.py
│   ├── apply_agent.py       # the main actor
│   └── notifier_agent.py
└── logs/
    └── orchestrator.log
```

---

## Known Limitations & How to Handle Them

### 🔴 Critical (must solve before production)

**1. CAPTCHA**
- **Problem**: Workday, LinkedIn, and others throw CAPTCHAs. Apply agent currently detects and stops.
- **Current behavior**: Job is marked `failed` with note "CAPTCHA encountered"
- **Fix options**:
  - Integrate [2captcha](https://2captcha.com) API (~$3/1000 solves)
  - Use [capsolver.com](https://capsolver.com) (faster, supports Cloudflare)
  - Semi-manual: notifier pings you when CAPTCHA hit, you solve manually
- **Code location**: `apply_agent.py` → `decide_next_step()` → `action == "captcha"`

**2. Login walls (LinkedIn Easy Apply / Indeed One-Click)**
- **Problem**: Easy Apply requires being logged in. The scraper hits public pages but applying needs a session.
- **Current behavior**: Apply agent will hit a login page and fail
- **Fix options**:
  - Add a login step in `apply_agent.py` before applying (store session cookies)
  - Use LinkedIn's official API (limited but ToS-safe)
  - For Indeed: create account, use browser to log in once, save cookies to file, load in Playwright
- **Complexity**: Medium — Playwright supports `context.storage_state()` to save/load sessions

**3. IP Banning (LinkedIn especially)**
- **Problem**: LinkedIn detects automation and bans IPs. Indeed is more lenient.
- **Current behavior**: Scraper will start returning empty results or 403s
- **Fix**: Add proxy support in `scraper_agent.py` and `apply_agent.py`
  ```python
  # In Playwright context:
  proxy={"server": "http://proxy-host:port", "username": "user", "password": "pass"}
  # In requests:
  proxies={"http": "...", "https": "..."}
  ```
- **Cheap proxy services**: [BrightData](https://brightdata.com), [IPRoyal](https://iproyal.com), [Smartproxy](https://smartproxy.com)

### 🟡 Important (improves reliability significantly)

**4. Workday ATS complexity**
- **Problem**: Workday uses iframes, custom components, multi-step flows, and non-standard dropdowns
- **Current behavior**: LLM may misidentify selectors; form fill success rate lower (~40-60% vs 80%+ for Greenhouse/Lever)
- **Fix**: Add Workday-specific detection and handling in `apply_agent.py`
  ```python
  if "myworkdayjobs.com" in page.url or "wd3.myworkday.com" in page.url:
      await handle_workday_form(page, job)
  ```
- **Priority**: High — Workday powers ~40% of enterprise applications

**5. Partial application cleanup**
- **Problem**: If agent crashes mid-form, job stays stuck at status `applying` forever
- **Current behavior**: Job is never retried or cleaned up
- **Fix**: Add a timeout reset in `orchestrator.py`
  ```python
  # Reset jobs stuck in 'applying' for >30 min back to 'approved'
  conn.execute("UPDATE jobs SET status='approved' WHERE status='applying' AND updated_at < datetime('now', '-30 minutes')")
  ```

**6. Resume format (PDF vs DOCX)**
- **Problem**: Some ATS systems (older Taleo, some custom) reject PDFs, want DOCX
- **Fix**: Keep both `profile/resume.pdf` and `profile/resume.docx`
- **Detection**: If upload fails with PDF, retry with DOCX

**7. URL deduplication with tracking params**
- **Problem**: Same job scraped as `linkedin.com/jobs/view/123?trk=abc` and `linkedin.com/jobs/view/123?trk=xyz`
- **Fix**: Strip query params before checking uniqueness
  ```python
  from urllib.parse import urlparse
  clean_url = urlparse(url)._replace(query="", fragment="").geturl()
  ```

**8. Free model latency during peak hours**
- **Problem**: OpenRouter prioritizes paid requests. Free tier can hit 30-60s response times at noon EST.
- **Fix**: Set a 90s timeout in `llm_client.py` (currently 60s). Schedule heavy apply work for off-peak hours (early morning, late night).

### 🟢 Nice to Have (future improvements)

**9. Cover letter personalization agent**
- **Current**: Template-based cover letter in `profile.json`
- **Improvement**: Add a dedicated cover letter agent that reads the full job description and writes a tailored 3-paragraph letter
- **When**: After core pipeline is stable
- **LLM**: Use DeepSeek R1 (best writing quality on free tier)

**10. Job quality scoring**
- **Current**: LLM gives a match_score 0-10 but it's not used to prioritize the queue
- **Improvement**: Apply to highest-scored jobs first
- **Fix**: Add `match_score` column to DB, sort `get_next_to_apply()` by score DESC

**11. Application tracking dashboard**
- **Current**: `python orchestrator.py status` shows CLI stats
- **Improvement**: Simple web dashboard (Flask + SQLite)
- **When**: Phase 2

**12. Multiple resume versions**
- **Current**: One resume for all applications
- **Improvement**: Keep 2-3 resume variants (backend focus, full-stack focus, leadership focus) and have the LLM pick the best one per job

**13. Salary negotiation flag**
- **When a job's listed salary is above your max target**, flag it separately — don't just apply, note it for careful follow-up

---

## Setup Guide (Quick Reference)

```bash
# 1. Clone / unzip project
cd job-autoapply

# 2. Install deps
pip install -r requirements.txt
playwright install chromium

# 3. Edit your profile
nano profile/profile.json          # fill in your real info
# add profile/resume.pdf            # your resume

# 4. Edit config
nano config.py                      # job queries, filters, salary min

# 5. Set env vars
export OPENROUTER_API_KEY="sk-or-your-key-here"
export NOTIFY_EMAIL="you@email.com"

# 6. Run (local test)
python orchestrator.py

# 7. Check status
python orchestrator.py status
```

---

## VM Deployment (DigitalOcean / AWS)

```bash
# On a fresh Ubuntu 22.04 droplet

# Install Python 3.11+
sudo apt update && sudo apt install python3-pip python3-venv -y

# Install Chromium dependencies for Playwright
sudo apt install -y libgbm-dev libasound2 libxss1 libatk-bridge2.0-0

# Set up project
git clone <your-repo> job-autoapply
cd job-autoapply
pip install -r requirements.txt
playwright install chromium --with-deps

# Set env vars permanently
echo 'export OPENROUTER_API_KEY="sk-or-..."' >> ~/.bashrc
source ~/.bashrc

# Run with pm2 (auto-restart on crash/reboot)
npm install -g pm2
pm2 start "python3 orchestrator.py" --name job-autoapply
pm2 startup   # generates a systemd command — run it
pm2 save
```

---

## Job Status Flow

```
new  →  approved  →  applying  →  applied   ✓
                  ↘             ↘  failed    (retry or manual)
         skipped                  captcha   (manual solve needed)
         review_needed            review_needed (human applies manually)
```

---

## Ethical & Legal Notes

- **ToS**: LinkedIn and Indeed prohibit automated scraping. You won't be sued but can get banned.
- **Quality over quantity**: Applying to 300 irrelevant jobs per day hurts your personal brand. Keep daily cap at 20-30 and tune filters well.
- **`REQUIRE_HUMAN_REVIEW` list**: Always add companies you really care about — write a custom cover letter and apply manually.
- **Data privacy**: Your profile.json contains PII. Don't commit it to a public repo. Use `.gitignore`.

---

## Phase Roadmap

### Phase 1 — Get it working (now)
- [x] Scraper (Indeed + LinkedIn public pages)
- [x] Filter agent (fast rules + LLM scoring)
- [x] Apply agent (Playwright + dynamic LLM form filling)
- [x] SQLite queue + daily stats
- [x] Notifier (email summary)
- [x] Orchestrator (auto-restart all agents)
- [ ] Edit `profile.json` with real data
- [ ] Add `resume.pdf`
- [ ] Get OpenRouter API key
- [ ] Test on 5 jobs manually (set `headless=False`)

### Phase 2 — Fix the blockers
- [ ] CAPTCHA handling (integrate 2captcha)
- [ ] Session/cookie management for LinkedIn Easy Apply
- [ ] Workday-specific form handler
- [ ] Partial application cleanup (stuck `applying` jobs)
- [ ] URL dedup fix (strip tracking params)

### Phase 3 — Scale & quality
- [ ] Residential proxy integration
- [ ] Cover letter personalization agent
- [ ] Match score prioritization
- [ ] Multiple resume variants
- [ ] Web dashboard (Flask)

---

## LLM Prompt Reference

### Form filling prompt (apply_agent.py)
The LLM receives:
- Job title, company, location
- Full candidate profile (profile.json)
- Simplified form HTML (inputs, labels, selects — capped at 8000 chars)

Returns: JSON array of `{action, selector, value}` instructions

### Filter prompt (filter_agent.py)
The LLM receives:
- Job title, company, location, salary range
- Candidate summary (inline, not full profile)

Returns: `{approved, confidence, reason, match_score, flag_for_review}`

### Next-step prompt (apply_agent.py)
The LLM receives:
- Current page URL + first 3000 chars of page text
- Job being applied to

Returns: `{action: continue|submit|done|error|captcha, submit_selector, reason}`

---

## Useful Commands

```bash
# View logs live
tail -f logs/orchestrator.log

# Check how many applied today
python -c "import database; database.init_db(); print(database.applied_today_count())"

# Reset stuck 'applying' jobs manually
python -c "
import database, sqlite3
with database.get_conn() as c:
    n = c.execute(\"UPDATE jobs SET status='approved' WHERE status='applying'\").rowcount
print(f'Reset {n} stuck jobs')
"

# Export all jobs to CSV
python orchestrator.py export

# See jobs needing review
python orchestrator.py status
```

---

*Last updated: April 2026*
*Stack: Python 3.11, Playwright, SQLite, OpenRouter (free tier), BeautifulSoup*