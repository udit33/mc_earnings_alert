import os
import re
import io
import csv
import json
from datetime import datetime, UTC
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
STATE_FILE = os.path.join(BASE_DIR, "ghost_state.json")
BOOK_FILE = os.path.join(BASE_DIR, "paper_book.json")
IST = ZoneInfo("Asia/Kolkata")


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


def get_nifty500_symbols() -> set[str]:
    url = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    rd = csv.DictReader(io.StringIO(r.text))
    return {row.get("Symbol", "").strip().upper() for row in rd if row.get("Symbol")}


def extract_news_lines(url: str) -> list[str]:
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    txt = re.sub(r"\s+", " ", BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True))
    lines = re.split(r"(?<=[.!?])\s+", txt)
    return [x for x in lines if 40 <= len(x) <= 240 and re.search(r"(share|stock|order|contract|approval|ban|focus|upgrade|downgrade|results)", x, re.I)][:280]


def extract_symbol(line: str, symbols: set[str]) -> str | None:
    for tok in re.findall(r"[A-Z0-9&\-.]+", line.upper()):
        tok = tok.replace(".NS", "")
        if tok in symbols:
            return tok
    return None


def news_score(line: str) -> int:
    t = line.lower()
    pos = ["contract", "order", "approval", "wins", "partnership", "upgrade", "record", "deal", "buy"]
    neg = ["ban", "debar", "downgrade", "decline", "loss", "warning", "miss", "sell"]
    return sum(1 for w in pos if w in t) - sum(1 for w in neg if w in t)


def nse_snapshot(symbol: str) -> dict:
    h = {"User-Agent": "Mozilla/5.0", "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"}
    out = {"ltp": None, "pchange": None, "vol": None, "bsr": None}
    try:
        q = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}", headers=h, timeout=15).json()
        p = q.get("priceInfo", {})
        out["ltp"] = p.get("lastPrice")
        out["pchange"] = p.get("pChange")
    except Exception:
        pass
    try:
        t = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}&section=trade_info", headers=h, timeout=15).json()
        md = t.get("marketDeptOrderBook", {})
        out["vol"] = md.get("tradeInfo", {}).get("totalTradedVolume")
        bq, sq = md.get("totalBuyQuantity"), md.get("totalSellQuantity")
        if isinstance(bq, (int, float)) and isinstance(sq, (int, float)) and sq > 0:
            out["bsr"] = bq / sq
    except Exception:
        pass
    return out


def conf_score(snap: dict) -> tuple[int, str]:
    s, notes = 0, []
    pch, bsr, vol = snap.get("pchange"), snap.get("bsr"), snap.get("vol")
    if isinstance(pch, (int, float)):
        if pch >= 1.2:
            s += 2; notes.append("strong momentum")
        elif pch >= 0.5:
            s += 1; notes.append("mild momentum")
    if isinstance(bsr, (int, float)) and bsr >= 1.1:
        s += 1; notes.append("buy pressure")
    if isinstance(vol, (int, float)) and vol >= 5:
        s += 1; notes.append("good volume")
    return s, (", ".join(notes) if notes else "confirmation pending")


def is_stale_move(snap: dict, threshold_pct: float) -> bool:
    pch = snap.get("pchange")
    return isinstance(pch, (int, float)) and abs(float(pch)) >= threshold_pct


def fetch_levels(symbol: str) -> dict:
    try:
        d = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}.NS?range=6mo&interval=1d",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=20
        ).json()
        res = d.get("chart", {}).get("result")
        if not res:
            return {"entry": None, "sl": None, "target": None, "resistance": None}
        q = res[0].get("indicators", {}).get("quote", [{}])[0]
        candles = [(h, l) for h, l in zip(q.get("high", []), q.get("low", [])) if h is not None and l is not None]
        candles = [(float(h), float(l)) for h, l in candles]
        if len(candles) < 25:
            return {"entry": None, "sl": None, "target": None, "resistance": None}
        resistance = max(h for h, _ in candles[-21:-1])
        sl = min(l for _, l in candles[-10:])
        entry = round(resistance * 1.002, 2)
        sl = round(sl, 2)
        risk = entry - sl
        if risk <= 0:
            return {"entry": None, "sl": None, "target": None, "resistance": round(resistance, 2)}
        return {
            "entry": entry,
            "sl": sl,
            "target": round(entry + 2 * risk, 2),
            "resistance": round(resistance, 2),
        }
    except Exception:
        return {"entry": None, "sl": None, "target": None, "resistance": None}


def load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        return json.load(open(STATE_FILE, "r", encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict):
    json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), indent=2)


def load_book() -> dict:
    if not os.path.exists(BOOK_FILE):
        return {"capital_start": 100000.0, "realized_pnl": 0.0, "trades": []}
    try:
        return json.load(open(BOOK_FILE, "r", encoding="utf-8"))
    except Exception:
        return {"capital_start": 100000.0, "realized_pnl": 0.0, "trades": []}


def save_book(book: dict):
    json.dump(book, open(BOOK_FILE, "w", encoding="utf-8"), indent=2)


def add_paper_trade(symbol: str, entry: float, sl: float, target: float, qty: int):
    book = load_book()
    today = datetime.now(IST).strftime("%Y-%m-%d")
    # one pending trade/day max
    for t in book.get("trades", []):
        if t.get("created_date") == today:
            return
    book.setdefault("trades", []).append({
        "created_date": today,
        "symbol": symbol,
        "entry": entry,
        "sl": sl,
        "target": target,
        "qty": qty,
        "status": "pending",
    })
    save_book(book)


def main():
    load_env(ENV_FILE)
    capital = float(os.getenv("CAPITAL", "100000"))
    risk_percent = float(os.getenv("RISK_PERCENT", "1.5"))
    stale_move_threshold_pct = float(os.getenv("STALE_MOVE_THRESHOLD_PCT", "2.5"))

    symbols = get_nifty500_symbols()
    sources = [
        ("MC", "https://www.moneycontrol.com/news/business/markets/"),
        ("ET", "https://economictimes.indiatimes.com/markets/stocks/news"),
    ]

    by_symbol = {}
    for src, url in sources:
        try:
            for line in extract_news_lines(url):
                sym = extract_symbol(line, symbols)
                if not sym:
                    continue
                sc = news_score(line)
                if sym not in by_symbol:
                    by_symbol[sym] = {"news": 0, "reason": f"[{src}] {line[:130]}"}
                by_symbol[sym]["news"] += sc
        except Exception:
            continue

    candidates = []
    for sym, d in by_symbol.items():
        if d["news"] <= 0:
            continue
        snap = nse_snapshot(sym)
        if is_stale_move(snap, stale_move_threshold_pct):
            continue
        csc, cnote = conf_score(snap)
        lv = fetch_levels(sym)
        if lv["entry"] is None:
            continue
        total = d["news"] + csc
        candidates.append((total, sym, d, snap, cnote, lv))

    candidates.sort(reverse=True, key=lambda x: x[0])
    now = datetime.now(IST).strftime("%d %b %Y %I:%M %p IST")

    if not candidates:
        send_telegram(f"👻 Ghost Trader Brief ({now})\n\nMood: Trap Zone\nCall: No-Trade\nReason: No fresh setup (stale-move/news filter active)")
        return

    total, sym, d, snap, cnote, lv = candidates[0]
    risk_rs = capital * (risk_percent / 100.0)
    qty = int(risk_rs // (lv["entry"] - lv["sl"])) if lv["entry"] > lv["sl"] else 0

    mood = "Risk-On" if total >= 4 else ("Choppy" if total >= 2 else "Trap Zone")
    invalid = f"Break below SL {lv['sl']}"

    msg = "\n".join([
        f"👻 Ghost Trader Brief ({now})",
        f"Mood: {mood}",
        "",
        f"Sniper Pick: {sym}",
        f"Confidence: {total}/10",
        f"Thesis: {d['reason']}",
        f"Market: LTP={snap.get('ltp')} | %Chg={snap.get('pchange')} | Vol={snap.get('vol')} | B/S={round(snap.get('bsr'),2) if isinstance(snap.get('bsr'),(int,float)) else 'NA'}",
        f"Setup: R={lv['resistance']} | Entry>{lv['entry']} | SL={lv['sl']} | T1={lv['target']}",
        f"Size: Risk ₹{int(risk_rs)} | Qty≈{qty}",
        f"What kills trade: {invalid}",
        f"Execution note: {cnote}",
        f"Freshness guard: stale move threshold {stale_move_threshold_pct}% (IST mode)",
    ])

    add_paper_trade(sym, lv['entry'], lv['sl'], lv['target'], qty)
    send_telegram(msg)

    state = load_state()
    state["last_symbol"] = sym
    state["last_time_ist"] = datetime.now(IST).isoformat()
    save_state(state)
    print(f"Sent ghost brief: {sym}")


if __name__ == "__main__":
    main()
