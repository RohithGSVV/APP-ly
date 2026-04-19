"""
agents/notifier_agent.py — Sends daily summary emails with application stats.
"""
import smtplib
import logging
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database as db
from config import NOTIFY_EMAIL, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS

logger = logging.getLogger("notifier")


def send_daily_summary():
    stats = db.get_stats(days=1)
    applied = db.get_jobs_by_status("applied")[-10:]  # last 10
    failed = db.get_jobs_by_status("failed")[-5:]
    review = db.get_jobs_by_status("review_needed")

    today = stats[0] if stats else {}

    lines = [
        f"<h2>Job AutoApply — Daily Summary ({datetime.now().strftime('%Y-%m-%d')})</h2>",
        f"<p><b>Scraped:</b> {today.get('scraped', 0)} | "
        f"<b>Approved:</b> {today.get('approved', 0)} | "
        f"<b>Applied:</b> {today.get('applied', 0)} | "
        f"<b>Failed:</b> {today.get('failed', 0)}</p>",
    ]

    if review:
        lines.append("<h3>⚠️ Needs Your Review</h3><ul>")
        for j in review:
            lines.append(f"<li><a href='{j['url']}'>{j['title']} @ {j['company']}</a> — {j.get('filter_reason','')}</li>")
        lines.append("</ul>")

    if applied:
        lines.append("<h3>✅ Recently Applied</h3><ul>")
        for j in applied:
            lines.append(f"<li><a href='{j['url']}'>{j['title']} @ {j['company']}</a> ({j.get('applied_at','')})</li>")
        lines.append("</ul>")

    if failed:
        lines.append("<h3>❌ Failed</h3><ul>")
        for j in failed:
            lines.append(f"<li>{j['title']} @ {j['company']} — {j.get('error_message','')}</li>")
        lines.append("</ul>")

    body = "\n".join(lines)

    if not SMTP_USER or not SMTP_PASS:
        logger.info("[Notifier] SMTP not configured, printing summary to console:")
        print(body)
        return

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"Job AutoApply Summary — {today.get('applied', 0)} applied today"
        msg["From"] = SMTP_USER
        msg["To"] = NOTIFY_EMAIL
        msg.attach(MIMEText(body, "html"))

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        logger.info(f"[Notifier] Summary sent to {NOTIFY_EMAIL}")
    except Exception as e:
        logger.error(f"[Notifier] Email failed: {e}")


def run_forever():
    logger.info("[Notifier] Starting notifier agent (sends daily at 8pm)...")
    while True:
        now = datetime.now()
        if now.hour == 20 and now.minute < 5:  # 8pm window
            send_daily_summary()
            time.sleep(300)  # don't send twice in same window
        time.sleep(60)


if __name__ == "__main__":
    run_forever()
