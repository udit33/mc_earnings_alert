import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from dateutil import parser as dtparser
from playwright.sync_api import sync_playwright

BASE_DIR = os.path.dirname(__file__)
STATE_FILE = os.path.join(BASE_DIR, "storage_state.json")
SEEN_FILE = os.path.join(BASE_DIR, "seen.json")
ENV_FILE = os.path.join(BASE_DIR, ".env")

# NIFTY 50 symbol roots (for simple name matching in scraped text)
NIFTY50_KEYWORDS = {
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO",
    "BAJAJFINSV", "BAJFINANCE", "BEL", "BHARTIARTL", "BPCL", "BRITANNIA", "CIPLA",
    "COALINDIA", "DRREDDY", "EICHERMOT", "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE",
    "HEROMOTOCO", "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDUSINDBK", "INFY", "ITC",
    "JIOFIN", "JSWSTEEL", "KOTAKBANK", "LT", "M&M", "MARUTI", "NESTLEIND", "NTPC",
    "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN", "SHRIRAMFIN", "SUNPHARMA",
    "TATACONSUM", "TATAMOTORS", "TATASTEEL", "TCS", "TECHM", "TITAN", "ULTRACEMCO", "WIPRO"
}


@dataclass
class Event:
    source: str
    company: str
    when_text: str
    when_dt: datetime | None
    raw: str
    link: str | None = None
    sentiment: str = "neutral"


def load_env(path: str):
    if not os.path.exists(path):
        return
    for line in open(path, "r", encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def fetch_html(url: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        kwargs = {"storage_state": STATE_FILE} if os.path.exists(STATE_FILE) else {}
        context = browser.new_context(**kwargs)
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        html = page.content()
        browser.close()
        return html


def check_mc_entitlement() -> tuple[bool, str]:
    token = os.getenv("MC_USER_TOKEN", "").strip()
    if not token:
        return False, "MC_USER_TOKEN missing"
    try:
        url = "https://www.moneycontrol.com/monitoring/mc_user_entitlements.php"
        r = requests.get(url, params={"user_token": token, "classic": "true"}, timeout=20)
        r.raise_for_status()
        data = r.json()
        # API returns status as string in current endpoint
        ok = str(data.get("status", "")) in {"0", "1"}
        if not ok:
            return False, f"entitlement status={data.get('status')}"
        products = data.get("products", {})
        if products:
            return True, f"entitlements ok ({len(products)} product(s))"
        return True, "entitlements ok"
    except Exception as e:
        return False, f"entitlement check failed: {e}"


def classify_sentiment(text: str) -> str:
    t = text.lower()
    pos = ["beat", "surge", "up", "growth", "profit rises", "strong"]
    neg = ["miss", "fall", "down", "decline", "loss", "weak"]
    p = sum(1 for w in pos if w in t)
    n = sum(1 for w in neg if w in t)
    if p > n:
        return "positive"
    if n > p:
        return "negative"
    return "neutral"


def abs_url(href: str | None) -> str | None:
    if not href:
        return None
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return f"https://www.moneycontrol.com{href}"
    return None


def parse_events(html: str, source: str) -> list[Event]:
    soup = BeautifulSoup(html, "html.parser")
    rows: list[tuple[str, str | None]] = []

    # Stronger table parsing
    for tr in soup.select("tr"):
        txt = " | ".join(td.get_text(" ", strip=True) for td in tr.select("th,td"))
        txt = re.sub(r"\s+", " ", txt).strip(" |")
        a = tr.find("a", href=True)
        if len(txt) >= 20:
            rows.append((txt, abs_url(a.get("href")) if a else None))

    # fallback on list items/cards containing relevant words
    for sel in ["li", "article", "div"]:
        for node in soup.select(sel):
            txt = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if re.search(r"(result|earnings|q[1-4]|quarter)", txt, re.I) and 20 <= len(txt) <= 240:
                a = node.find("a", href=True)
                rows.append((txt, abs_url(a.get("href")) if a else None))

    events = []
    seen = set()
    date_regex = re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)

    for row, link in rows:
        if row in seen:
            continue
        seen.add(row)

        if not re.search(r"(result|earnings|q[1-4]|quarter)", row, re.I):
            continue

        parts = [p.strip() for p in row.split("|") if p.strip()]
        company = parts[0][:80] if parts else "Unknown"
        date_part = next((p for p in parts if date_regex.search(p)), "")

        when_dt = None
        if date_part:
            try:
                when_dt = dtparser.parse(date_part, dayfirst=True, fuzzy=True)
            except Exception:
                when_dt = None

        events.append(
            Event(
                source=source,
                company=company,
                when_text=date_part or "N/A",
                when_dt=when_dt,
                raw=row[:300],
                link=link,
                sentiment=classify_sentiment(row),
            )
        )

    return events


def load_seen() -> set[str]:
    if not os.path.exists(SEEN_FILE):
        return set()
    try:
        data = json.load(open(SEEN_FILE, "r", encoding="utf-8"))
        return set(data)
    except Exception:
        return set()


def save_seen(items: set[str]):
    json.dump(sorted(items), open(SEEN_FILE, "w", encoding="utf-8"), indent=2)


def event_id(e: Event) -> str:
    key = f"{e.source}|{e.company}|{e.when_text}|{e.raw}"
    return hashlib.sha1(key.encode()).hexdigest()


def in_watchlist(company: str, watchlist: list[str]) -> bool:
    if not watchlist:
        return True
    c = company.lower()
    return any(w.lower() in c for w in watchlist)


def is_nifty50(company: str) -> bool:
    c = re.sub(r"\s+", "", company.upper())
    return any(k in c for k in NIFTY50_KEYWORDS)


def classify_event_window(e: Event, now: datetime, upcoming_hours: int, recent_hours: int) -> str | None:
    if not e.when_dt:
        return None
    delta_h = (e.when_dt - now).total_seconds() / 3600
    if 0 <= delta_h <= upcoming_hours:
        return "upcoming"
    if -recent_hours <= delta_h < 0:
        return "recent"
    return None


def format_alert(upcoming: list[Event], recent: list[Event]) -> str:
    now = datetime.now()
    head = f"📊 Nifty 50 Earnings/Results Update ({now.strftime('%d %b %Y %H:%M')})"
    lines = [head, ""]

    if upcoming:
        lines.append("⏳ Upcoming (next window):")
        for e in upcoming[:12]:
            date_txt = e.when_dt.strftime("%d %b %Y %H:%M") if e.when_dt else e.when_text
            emo = "🟢" if e.sentiment == "positive" else ("🔴" if e.sentiment == "negative" else "🟡")
            lines.append(f"• {e.company} | {e.source} | {date_txt} | {emo} {e.sentiment}")
            if e.link:
                lines.append(f"  ↳ {e.link}")
        lines.append("")

    if recent:
        lines.append("✅ Recent (last window):")
        for e in recent[:12]:
            date_txt = e.when_dt.strftime("%d %b %Y %H:%M") if e.when_dt else e.when_text
            emo = "🟢" if e.sentiment == "positive" else ("🔴" if e.sentiment == "negative" else "🟡")
            lines.append(f"• {e.company} | {e.source} | {date_txt} | {emo} {e.sentiment}")
            if e.link:
                lines.append(f"  ↳ {e.link}")
        lines.append("")

    if not upcoming and not recent:
        lines.append("No qualifying events in current window.")

    extra = max(0, len(upcoming) - 12) + max(0, len(recent) - 12)
    if extra:
        lines.append(f"...and {extra} more")

    return "\n".join(lines).strip()


def send_telegram(msg: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    r = requests.post(url, json={"chat_id": chat_id, "text": msg}, timeout=20)
    r.raise_for_status()


def main():
    load_env(ENV_FILE)

    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--test-message", action="store_true", help="Send a test Telegram message and exit")
    parser.add_argument("--daily-summary", action="store_true", help="Send a daily summary (ignores dedup)")
    args = parser.parse_args()

    if args.test_message:
        test_msg = f"✅ Test alert from mc_earnings_alert ({datetime.now().strftime('%d %b %Y %H:%M')})"
        if args.dry_run:
            print(test_msg)
        else:
            send_telegram(test_msg)
            print("Sent test Telegram message")
        return

    earnings_url = os.getenv("MC_EARNINGS_URL", "https://www.moneycontrol.com/markets/earnings/")
    results_url = os.getenv("MC_RESULTS_URL", "https://www.moneycontrol.com/stocks/results/")
    watchlist = [x.strip() for x in os.getenv("WATCHLIST", "").split(",") if x.strip()]
    nifty50_only = os.getenv("NIFTY50_ONLY", "false").strip().lower() in {"1", "true", "yes", "on"}

    ent_ok, ent_msg = check_mc_entitlement()
    print(f"Moneycontrol entitlement: {'OK' if ent_ok else 'WARN'} - {ent_msg}")

    html1 = fetch_html(earnings_url)
    html2 = fetch_html(results_url)

    events = parse_events(html1, "Earnings") + parse_events(html2, "Results")
    if nifty50_only:
        events = [e for e in events if is_nifty50(e.company)]
    elif watchlist:
        events = [e for e in events if in_watchlist(e.company, watchlist)]

    upcoming_hours = int(os.getenv("UPCOMING_HOURS", "24"))
    recent_hours = int(os.getenv("RECENT_HOURS", "24"))
    now = datetime.now()

    # keep near-term items first when dates are parseable
    def key(e: Event):
        return e.when_dt or (now + timedelta(days=3650))

    events.sort(key=key)

    filtered = []
    for e in events:
        bucket = classify_event_window(e, now, upcoming_hours, recent_hours)
        if bucket:
            filtered.append((e, bucket))

    if not filtered:
        print("No qualifying events in window.")
        return

    old_seen = load_seen()
    fresh = [(e, b) for (e, b) in filtered if event_id(e) not in old_seen]

    # daily summary sends all qualifying items in the window, even if seen
    send_items = filtered if args.daily_summary else fresh

    if not send_items:
        print("No new events." if not args.daily_summary else "No qualifying events for daily summary.")
        return

    upcoming = [e for (e, b) in send_items if b == "upcoming"]
    recent = [e for (e, b) in send_items if b == "recent"]

    msg = format_alert(upcoming, recent)
    if args.daily_summary:
        msg = "🗓️ Daily Summary\n" + msg
    if args.dry_run:
        print(msg)
    else:
        send_telegram(msg)
        print(f"Sent {len(send_items)} events to Telegram")

    if not args.daily_summary:
        for e, _ in fresh:
            old_seen.add(event_id(e))
        save_seen(old_seen)


if __name__ == "__main__":
    main()
