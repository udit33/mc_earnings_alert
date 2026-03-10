import json
import os
from datetime import datetime, UTC

import requests

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
BOOK_FILE = os.path.join(BASE_DIR, "paper_book.json")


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


def load_book() -> dict:
    if not os.path.exists(BOOK_FILE):
        return {"capital_start": 100000.0, "realized_pnl": 0.0, "trades": []}
    try:
        return json.load(open(BOOK_FILE, "r", encoding="utf-8"))
    except Exception:
        return {"capital_start": 100000.0, "realized_pnl": 0.0, "trades": []}


def save_book(book: dict):
    json.dump(book, open(BOOK_FILE, "w", encoding="utf-8"), indent=2)


def fetch_ltp(symbol: str):
    h = {"User-Agent": "Mozilla/5.0", "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"}
    try:
        d = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}", headers=h, timeout=15).json()
        p = d.get("priceInfo", {})
        return p.get("lastPrice")
    except Exception:
        return None


def summarize(book: dict) -> str:
    open_trades = [t for t in book["trades"] if t.get("status") in {"pending", "open"}]
    closed = [t for t in book["trades"] if t.get("status", "").startswith("closed_")]
    wins = [t for t in closed if t.get("pnl", 0) > 0]
    capital_now = book.get("capital_start", 100000.0) + book.get("realized_pnl", 0.0)
    wr = (len(wins) / len(closed) * 100.0) if closed else 0.0
    return (
        f"📒 Paper Book\n"
        f"Capital Start: ₹{int(book.get('capital_start', 100000))}\n"
        f"Capital Now: ₹{int(capital_now)}\n"
        f"Realized PnL: ₹{int(book.get('realized_pnl', 0))}\n"
        f"Closed Trades: {len(closed)} | Win Rate: {wr:.1f}%\n"
        f"Open/Pending: {len(open_trades)}"
    )


def run_cycle(notify: bool = True):
    load_env(ENV_FILE)
    book = load_book()
    changes = []

    for t in book.get("trades", []):
        status = t.get("status")
        if status not in {"pending", "open"}:
            continue
        ltp = fetch_ltp(t["symbol"])
        if ltp is None:
            continue

        t["last_ltp"] = ltp

        if status == "pending" and ltp >= t["entry"]:
            t["status"] = "open"
            t["opened_at"] = datetime.now(UTC).isoformat()
            changes.append(f"🟢 OPEN {t['symbol']} at ~{ltp}")

        if t.get("status") == "open":
            if ltp >= t["target"]:
                t["status"] = "closed_target"
                t["closed_at"] = datetime.now(UTC).isoformat()
                t["exit"] = ltp
                t["pnl"] = (ltp - t["entry"]) * t["qty"]
                book["realized_pnl"] = book.get("realized_pnl", 0.0) + t["pnl"]
                changes.append(f"🎯 TARGET {t['symbol']} | PnL ₹{int(t['pnl'])}")
            elif ltp <= t["sl"]:
                t["status"] = "closed_sl"
                t["closed_at"] = datetime.now(UTC).isoformat()
                t["exit"] = ltp
                t["pnl"] = (ltp - t["entry"]) * t["qty"]
                book["realized_pnl"] = book.get("realized_pnl", 0.0) + t["pnl"]
                changes.append(f"🛑 SL {t['symbol']} | PnL ₹{int(t['pnl'])}")

    save_book(book)

    if notify and changes:
        msg = "📡 Paper Trading Update\n\n" + "\n".join(changes[:10]) + "\n\n" + summarize(book)
        send_telegram(msg)


if __name__ == "__main__":
    run_cycle(notify=True)
