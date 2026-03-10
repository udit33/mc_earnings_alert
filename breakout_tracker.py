import json
import os
from datetime import datetime, UTC

import requests

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
WATCH_FILE = os.path.join(BASE_DIR, "breakout_watchlist.json")
TRACK_STATE = os.path.join(BASE_DIR, "breakout_tracker_state.json")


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
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat_id, "text": msg}, timeout=20)
    r.raise_for_status()


def fetch_ltp(symbol: str):
    h = {"User-Agent": "Mozilla/5.0", "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"}
    try:
        d = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}", headers=h, timeout=15).json()
        p = d.get("priceInfo", {})
        return p.get("lastPrice"), p.get("pChange")
    except Exception:
        return None, None


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        return json.load(open(path, "r", encoding="utf-8"))
    except Exception:
        return default


def save_json(path, data):
    json.dump(data, open(path, "w", encoding="utf-8"), indent=2)


def main():
    load_env(ENV_FILE)
    watch = load_json(WATCH_FILE, {"candidates": []})
    if not watch.get("candidates"):
        print("No tracked candidates yet.")
        return

    state = load_json(TRACK_STATE, {})
    alerts = []

    for c in watch.get("candidates", []):
        sym = c.get("symbol")
        entry = c.get("entry")
        sl = c.get("sl")
        target = c.get("target")
        if not sym or entry is None:
            continue
        ltp, pch = fetch_ltp(sym)
        if ltp is None:
            continue

        status = "watch"
        if ltp >= target:
            status = "target_hit"
        elif ltp >= entry:
            status = "breakout"
        elif sl is not None and ltp <= sl:
            status = "sl_breach"

        prev = state.get(sym)
        if prev != status:
            state[sym] = status
            emoji = {"watch": "👀", "breakout": "🚀", "target_hit": "🎯", "sl_breach": "🛑"}.get(status, "ℹ️")
            alerts.append(f"{emoji} {sym}: {status} | LTP={ltp} | Entry={entry} | SL={sl} | T1={target} | %Chg={pch}")

    if alerts:
        header = f"📡 Breakout Tracker Update ({datetime.now(UTC).strftime('%d %b %H:%M UTC')})"
        send_telegram(header + "\n\n" + "\n".join(alerts[:10]))
        print(f"Sent {len(alerts)} tracker alerts")
    else:
        print("No status changes")

    save_json(TRACK_STATE, state)


if __name__ == "__main__":
    main()
