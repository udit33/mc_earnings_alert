import os
import re
import csv
import io
from datetime import datetime, UTC

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
SEEN_FILE = os.path.join(BASE_DIR, "seen_nifty500_digest.txt")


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
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    r = requests.post(url, json={"chat_id": chat_id, "text": msg}, timeout=20)
    r.raise_for_status()


def get_nifty500_names() -> set[str]:
    url = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    reader = csv.DictReader(io.StringIO(r.text))
    names = set()
    symbols = set()
    for row in reader:
        n = (row.get("Company Name") or "").upper()
        s = (row.get("Symbol") or "").upper()
        if n:
            names.add(re.sub(r"[^A-Z0-9 ]", "", n))
        if s:
            symbols.add(s)
    return names | symbols


def extract_lines(url: str) -> list[str]:
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    chunks = re.split(r"(?<=[\.!?])\s+", text)
    out = []
    for c in chunks:
        if 40 <= len(c) <= 260 and re.search(r"(share|stock|results|order|contract|approval|ban|focus|in\snews)", c, re.I):
            out.append(c)
    return out[:250]


def is_relevant(line: str, nifty_keys: set[str]) -> bool:
    u = line.upper()
    # quick symbol/company key hit
    for k in nifty_keys:
        if len(k) >= 4 and k in u:
            return True
    return False


def load_seen() -> set[str]:
    if not os.path.exists(SEEN_FILE):
        return set()
    return set(x.strip() for x in open(SEEN_FILE, "r", encoding="utf-8") if x.strip())


def save_seen(items: set[str]):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        for x in sorted(items):
            f.write(x + "\n")


def clean_line(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\b(Feb|Jan|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b\s+\d{1,2},\s+\d{4}.*$", "", s, flags=re.I)
    return s[:200]


def detect_impact(line: str) -> tuple[str, str]:
    t = line.lower()
    bull = ["contract", "order", "approval", "wins", "win", "partnership", "upgrade", "surge", "record", "deal", "buy"]
    bear = ["ban", "debar", "downgrade", "fall", "decline", "loss", "warning", "miss", "sell"]
    b = sum(1 for w in bull if w in t)
    r = sum(1 for w in bear if w in t)
    if b > r:
        return ("🟢 BULLISH", "Positive trigger")
    if r > b:
        return ("🔴 BEARISH", "Negative trigger")
    return ("🟡 WATCH", "Needs price confirmation")


def extract_stock_hint(line: str) -> str:
    m = re.match(r"([A-Za-z0-9&\-\.' ]+?)\s+(shares?|stock)\b", line, flags=re.I)
    if m:
        return m.group(1).strip().title()
    # fallback: first 4 words
    words = line.split()
    return " ".join(words[:4]).strip().title()


def format_digest(items: list[tuple[str, str]]) -> str:
    now = datetime.now(UTC).strftime("%d %b %H:%M UTC")
    lines = [
        "📌 NIFTY500 NEWS IMPACT (ACTION FORMAT)",
        f"🕒 {now}",
        "",
        "Format: Stock | Impact | Why",
        "",
    ]

    for i, (src, raw) in enumerate(items[:8], 1):
        line = clean_line(raw)
        tag, why = detect_impact(line)
        stock = extract_stock_hint(line)
        lines.append(f"{i}) {stock}")
        lines.append(f"   {tag} | {why}")
        lines.append(f"   Source: {src}")
        lines.append(f"   News: {line}")
        lines.append("")

    extra = max(0, len(items) - 8)
    if extra:
        lines.append(f"+ {extra} more headlines hidden for clarity")

    lines.append("Reply 'breakout list' to get only top tradable setups.")
    return "\n".join(lines).strip()


def main():
    load_env(ENV_FILE)
    nifty_keys = get_nifty500_names()

    sources = [
        ("Moneycontrol", "https://www.moneycontrol.com/news/business/markets/"),
        ("ET Markets", "https://economictimes.indiatimes.com/markets/stocks/news"),
    ]

    seen = load_seen()
    fresh = []

    for src, url in sources:
        try:
            lines = extract_lines(url)
            for ln in lines:
                if is_relevant(ln, nifty_keys):
                    key = f"{src}|{ln[:180]}"
                    if key not in seen:
                        fresh.append((src, ln))
                        seen.add(key)
        except Exception:
            continue

    if not fresh:
        print("No new Nifty500-impact headlines.")
        return

    send_telegram(format_digest(fresh[:12]))
    save_seen(seen)
    print(f"Sent {len(fresh[:12])} headlines")


if __name__ == "__main__":
    main()
