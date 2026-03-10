import os
import re
import json
import html
import xml.etree.ElementTree as ET
from datetime import datetime, UTC

import requests

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
STATE_FILE = os.path.join(BASE_DIR, "x_tracker_state.json")

HANDLE = os.getenv("X_TRACK_HANDLE", "rdkriplani")
RSS_URL = lambda h: f"https://nitter.net/{h}/rss"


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
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": msg},
        timeout=20,
    )
    r.raise_for_status()


def load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {"seen": []}
    try:
        return json.load(open(STATE_FILE, "r", encoding="utf-8"))
    except Exception:
        return {"seen": []}


def save_state(state: dict):
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), indent=2)


def clean_text(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fetch_items(handle: str) -> list[dict]:
    r = requests.get(RSS_URL(handle), headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.text)
    items = []
    for item in root.findall("./channel/item"):
        guid = (item.findtext("guid") or "").strip()
        title = clean_text(item.findtext("title") or "")
        desc = clean_text(item.findtext("description") or "")
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        items.append({"guid": guid, "title": title, "desc": desc, "link": link, "pub": pub})
    return items


def main():
    load_env(ENV_FILE)
    handle = os.getenv("X_TRACK_HANDLE", "rdkriplani").strip().lstrip("@")
    state = load_state()
    seen = set(state.get("seen", []))

    items = fetch_items(handle)
    fresh = [x for x in items if x.get("guid") and x["guid"] not in seen]

    if not fresh:
        print("No new posts")
        return

    fresh = fresh[:5]
    now = datetime.now(UTC).strftime("%d %b %H:%M UTC")
    lines = [f"🐦 X Tracker: @{handle}", f"🕒 {now}", ""]
    for i, it in enumerate(fresh, 1):
        text = it["title"] if len(it["title"]) > 3 else it["desc"]
        lines.append(f"{i}) {text[:220]}")
        if it.get("link"):
            lines.append(f"   {it['link']}")
        lines.append("")

    send_telegram("\n".join(lines).strip())

    for it in items[:30]:
        if it.get("guid"):
            seen.add(it["guid"])
    state["seen"] = sorted(list(seen))[-200:]
    save_state(state)
    print(f"Sent {len(fresh)} new posts")


if __name__ == "__main__":
    main()
