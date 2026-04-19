# Job AutoApply — Multi-Agent System

Automatically scrapes, filters, and applies to jobs using free LLMs via OpenRouter.

## Cost
- **LLMs**: $0 (OpenRouter free tier — rotates between Llama 3.3 70B, DeepSeek R1, Gemma 3, Qwen 2.5)
- **VM**: ~$6/month (DigitalOcean 1GB droplet or equivalent)
- **Total for testing**: basically just VM cost

## Setup

### 1. Get your free OpenRouter key
Sign up at https://openrouter.ai — no credit card needed.
Copy your API key.

### 2. Install dependencies
```bash
pip install -r requirements.txt
playwright install chromium
```

### 3. Configure your profile
Edit `profile/profile.json` with your real details — name, experience, skills, etc.
Add your resume PDF at `profile/resume.pdf`.

### 4. Set environment variables
```bash
export OPENROUTER_API_KEY="sk-or-your-key-here"
export NOTIFY_EMAIL="you@gmail.com"
# Optional: for email notifications
export SMTP_USER="you@gmail.com"
export SMTP_PASS="your-app-password"
```

### 5. Adjust filters in config.py
- `JOB_SEARCH_QUERIES` — what to search for
- `JOB_LOCATIONS` — where
- `TITLE_WHITELIST / BLACKLIST` — title filters
- `MIN_SALARY` — skip low-paying roles
- `REQUIRE_HUMAN_REVIEW` — companies to not auto-apply to

### 6. Run
```bash
# Start everything
python orchestrator.py

# Check status anytime
python orchestrator.py status

# Export to CSV
python orchestrator.py export
```

## Architecture

```
scraper_agent  →  job queue (SQLite)  →  filter_agent  →  apply_agent
                                                              ↓
                                                    Playwright browser
                                                    + LLM reads forms
                                                              ↓
                                                    status_tracker + notifier
```

## Running on a VM (production)

Use `pm2` or `systemd` to keep the orchestrator alive:
```bash
# With pm2 (Node.js):
npm install -g pm2
pm2 start "python orchestrator.py" --name job-autoapply
pm2 startup   # auto-restart on reboot
pm2 save

# Or a simple systemd service:
# See docs/systemd.md
```

## Important notes
- Free tier limit: 200 requests/day per model. The system rotates 4 models = ~800/day.
- At ~3 LLM calls per application, that's ~250 applications/day theoretical max.
- The daily cap in config.py is set to 30 by default — increase carefully.
- Some job sites (especially LinkedIn) may block scraping. Use a residential proxy for production.
- Always review `REQUIRE_HUMAN_REVIEW` list — don't auto-apply to dream companies.

## Debugging
Set `headless=False` in `apply_agent.py` to watch the browser in action.
Logs are written to `logs/`.
