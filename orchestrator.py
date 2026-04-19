"""
orchestrator.py — Launches all agents as parallel subprocesses.
Run this once on your VM and it manages everything.

Usage:
    python orchestrator.py          # start all agents
    python orchestrator.py status   # show queue stats
    python orchestrator.py export   # export jobs to CSV
"""
import sys
import time
import subprocess
import logging
import database as db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("logs/orchestrator.log"),
    ]
)
logger = logging.getLogger("orchestrator")

AGENTS = [
    {"name": "scraper",  "script": "agents/scraper_agent.py"},
    {"name": "filter",   "script": "agents/filter_agent.py"},
    {"name": "apply",    "script": "agents/apply_agent.py"},
    {"name": "notifier", "script": "agents/notifier_agent.py"},
]


def start_agents():
    """Launch all agents as subprocesses. Restart any that crash."""
    db.init_db()
    logger.info("=" * 50)
    logger.info("Job AutoApply — Starting all agents")
    logger.info("=" * 50)

    procs = {}
    for agent in AGENTS:
        p = subprocess.Popen(
            [sys.executable, agent["script"]],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        procs[agent["name"]] = {"proc": p, "script": agent["script"]}
        logger.info(f"Started {agent['name']} (PID {p.pid})")

    logger.info("All agents running. Press Ctrl+C to stop.")

    try:
        while True:
            for name, info in procs.items():
                if info["proc"].poll() is not None:
                    exit_code = info["proc"].returncode
                    logger.warning(f"Agent '{name}' crashed (exit {exit_code}). Restarting...")
                    time.sleep(5)
                    p = subprocess.Popen(
                        [sys.executable, info["script"]],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                    )
                    info["proc"] = p
                    logger.info(f"Restarted {name} (PID {p.pid})")
            time.sleep(10)
    except KeyboardInterrupt:
        logger.info("Shutting down all agents...")
        for name, info in procs.items():
            info["proc"].terminate()
            logger.info(f"Stopped {name}")


def show_status():
    db.init_db()
    stats = db.get_stats(days=7)
    print("\n── Daily Stats (last 7 days) ────────────────")
    print(f"{'Date':<12} {'Scraped':>8} {'Approved':>9} {'Applied':>8} {'Failed':>7} {'Skipped':>8}")
    for s in stats:
        print(f"{s['date']:<12} {s.get('scraped',0):>8} {s.get('approved',0):>9} "
              f"{s.get('applied',0):>8} {s.get('failed',0):>7} {s.get('skipped',0):>8}")

    review = db.get_jobs_by_status("review_needed")
    if review:
        print(f"\n── Needs Your Review ({len(review)}) ─────────────────")
        for j in review:
            print(f"  {j['title']} @ {j['company']}")
            print(f"  → {j['url']}")
            print(f"  Reason: {j.get('filter_reason', '')}\n")

    queue = db.get_jobs_by_status("approved")
    print(f"\n── Queue: {len(queue)} jobs approved and waiting to apply")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == "status":
            show_status()
        elif cmd == "export":
            db.export_to_csv()
            print("Exported to jobs_export.csv")
        else:
            print(f"Unknown command: {cmd}")
    else:
        start_agents()
