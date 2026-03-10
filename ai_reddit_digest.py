import os
import re
import html
import xml.etree.ElementTree as ET
from datetime import datetime, UTC

import requests

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")

SUBS = [
    "MachineLearning",
    "LocalLLaMA",
    "artificial",
    "ChatGPT",
    "OpenAI",
]


def load_env(path: str):
    if not os.path.exists(path):
        return
    for line in open(path, "r", encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def send_telegram(msg: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat_id, "text": msg}, timeout=25)
    r.raise_for_status()


def clean(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fetch_sub(sub: str, limit: int = 2):
    url = f"https://www.reddit.com/r/{sub}/hot/.rss"
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    r.raise_for_status()
    root = ET.fromstring(r.text)
    entries = []
    # atom feed
    for e in root.findall("{http://www.w3.org/2005/Atom}entry")[:limit]:
        title = clean(e.findtext("{http://www.w3.org/2005/Atom}title"))
        link_el = e.find("{http://www.w3.org/2005/Atom}link")
        link = link_el.attrib.get("href", "") if link_el is not None else ""
        entries.append((title, link))
    return entries


def main():
    load_env(ENV_FILE)
    now = datetime.now(UTC).strftime("%d %b %Y %H:%M UTC")
    lines = [f"🤖 Daily AI Reddit Digest", f"🕖 7 PM update | {now}", ""]

    total = 0
    for sub in SUBS:
        try:
            items = fetch_sub(sub, limit=2)
        except Exception:
            continue
        if not items:
            continue
        lines.append(f"r/{sub}")
        for t, l in items:
            lines.append(f"• {t[:140]}")
            if l:
                lines.append(f"  {l}")
            total += 1
        lines.append("")

    if total == 0:
        lines.append("No updates fetched right now.")

    send_telegram("\n".join(lines).strip())
    print(f"Sent {total} items")


if __name__ == "__main__":
    main()
