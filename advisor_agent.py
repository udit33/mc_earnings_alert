import os
import re
import csv
import io
import json
from datetime import datetime, UTC

import requests
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(__file__)
ENV_FILE = os.path.join(BASE_DIR, ".env")
STATE_FILE = os.path.join(BASE_DIR, "advisor_state.json")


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


def get_nifty500_symbols() -> set[str]:
    url = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    reader = csv.DictReader(io.StringIO(r.text))
    return {row.get("Symbol", "").strip().upper() for row in reader if row.get("Symbol")}


def extract_lines(url: str) -> list[str]:
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    txt = re.sub(r"\s+", " ", BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True))
    return [
        c for c in re.split(r"(?<=[.!?])\s+", txt)
        if 40 <= len(c) <= 260 and re.search(r"(share|stock|order|contract|approval|ban|focus|breakout|upgrade|downgrade)", c, re.I)
    ][:300]


def impact_score(line: str) -> int:
    t = line.lower()
    pos = ["contract", "order", "approval", "wins", "win", "partnership", "upgrade", "breakout", "surge", "record", "deal", "buy"]
    neg = ["ban", "debar", "downgrade", "fall", "decline", "loss", "warning", "miss", "sell"]
    return sum(1 for w in pos if w in t) - sum(1 for w in neg if w in t)


def extract_symbol(line: str, symbols: set[str]) -> str | None:
    for tok in re.findall(r"[A-Z0-9&\-.]+", line.upper()):
        tok = tok.replace(".NS", "")
        if tok in symbols:
            return tok
    return None


def fetch_nse_quote_snapshot(symbol: str) -> dict:
    h = {"User-Agent": "Mozilla/5.0", "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"}
    out = {"pchange": None, "last_price": None, "volume": None, "buy_sell_ratio": None}
    try:
        q = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}", headers=h, timeout=15).json().get("priceInfo", {})
        out["pchange"] = q.get("pChange")
        out["last_price"] = q.get("lastPrice")
    except Exception:
        pass
    try:
        t = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}&section=trade_info", headers=h, timeout=15).json().get("marketDeptOrderBook", {})
        ti = t.get("tradeInfo", {})
        out["volume"] = ti.get("totalTradedVolume")
        bq, sq = t.get("totalBuyQuantity"), t.get("totalSellQuantity")
        if isinstance(bq, (int, float)) and isinstance(sq, (int, float)) and sq > 0:
            out["buy_sell_ratio"] = bq / sq
    except Exception:
        pass
    return out


def confirmation_score(snap: dict) -> tuple[int, str]:
    score, notes = 0, []
    pch, bsr, vol = snap.get("pchange"), snap.get("buy_sell_ratio"), snap.get("volume")
    if isinstance(pch, (int, float)):
        if pch >= 1.2:
            score += 2
            notes.append("strong price momentum")
        elif pch >= 0.5:
            score += 1
            notes.append("mild price momentum")
    if isinstance(bsr, (int, float)) and bsr >= 1.1:
        score += 1
        notes.append("buy quantity leading")
    if isinstance(vol, (int, float)) and vol >= 5:
        score += 1
        notes.append("healthy traded volume")
    if not notes:
        notes.append("confirmation pending")
    return score, ", ".join(notes)


def fetch_history(symbol: str) -> list[dict]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}.NS?range=6mo&interval=1d"
    try:
        d = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20).json()
        result = d.get("chart", {}).get("result")
        if not result:
            return []
        q = result[0].get("indicators", {}).get("quote", [{}])[0]
        out = []
        for h, l, c in zip(q.get("high", []), q.get("low", []), q.get("close", [])):
            if h is None or l is None or c is None:
                continue
            out.append({"high": float(h), "low": float(l), "close": float(c)})
        return out
    except Exception:
        return []


def levels(candles: list[dict]) -> dict:
    if len(candles) < 25:
        return {"entry": None, "sl": None, "target": None, "resistance": None}
    recent = candles[-21:-1]
    resistance = max(c["high"] for c in recent)
    swing_low = min(c["low"] for c in candles[-10:])
    entry = round(resistance * 1.002, 2)
    sl = round(swing_low, 2)
    risk = entry - sl
    if risk <= 0:
        return {"entry": None, "sl": None, "target": None, "resistance": round(resistance, 2)}
    return {"entry": entry, "sl": sl, "target": round(entry + 2 * risk, 2), "resistance": round(resistance, 2)}


def load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        return json.load(open(STATE_FILE, "r", encoding="utf-8"))
    except Exception:
        return {}


def save_state(s: dict):
    json.dump(s, open(STATE_FILE, "w", encoding="utf-8"), indent=2)


def main():
    load_env(ENV_FILE)
    capital = float(os.getenv("CAPITAL", "100000"))
    risk_percent = float(os.getenv("RISK_PERCENT", "1.5"))

    state = load_state()
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    if state.get("last_sent_date") == today:
        print("Already sent today's trade idea.")
        return

    symbols = get_nifty500_symbols()
    sources = [
        ("Moneycontrol", "https://www.moneycontrol.com/news/business/markets/"),
        ("ET", "https://economictimes.indiatimes.com/markets/stocks/news"),
    ]

    by_symbol = {}
    for src, url in sources:
        try:
            lines = extract_lines(url)
        except Exception:
            continue
        for ln in lines:
            sym = extract_symbol(ln, symbols)
            if not sym:
                continue
            sc = impact_score(ln)
            if sym not in by_symbol:
                by_symbol[sym] = {"news": 0, "reason": f"[{src}] {ln[:140]}"}
            by_symbol[sym]["news"] += sc

    candidates = []
    for sym, data in by_symbol.items():
        if data["news"] <= 0:
            continue
        snap = fetch_nse_quote_snapshot(sym)
        cscore, cnote = confirmation_score(snap)
        lv = levels(fetch_history(sym))
        if lv["entry"] is None:
            continue
        total = data["news"] + cscore
        candidates.append((total, sym, data, snap, cnote, lv))

    candidates.sort(reverse=True, key=lambda x: x[0])
    if not candidates:
        msg = "📭 Swing Advisor: No clean setup today (No-Trade Day)."
        send_telegram(msg)
        state["last_sent_date"] = today
        state["last_symbol"] = None
        save_state(state)
        print("No trade day sent")
        return

    total, sym, data, snap, cnote, lv = candidates[0]
    risk_per_share = lv["entry"] - lv["sl"]
    risk_rupees = capital * (risk_percent / 100.0)
    qty = int(risk_rupees // risk_per_share) if risk_per_share > 0 else 0

    msg = "\n".join([
        "🎯 Daily Swing Trade Idea (1/Day)",
        f"Date: {today}",
        "",
        f"Stock: {sym}",
        f"Confidence: {total}/10",
        f"Why: {data['reason']}",
        f"Market: LTP={snap.get('last_price')} | %Chg={snap.get('pchange')} | Vol={snap.get('volume')} | B/S={round(snap.get('buy_sell_ratio'),2) if isinstance(snap.get('buy_sell_ratio'),(int,float)) else 'NA'}",
        f"Setup: R={lv['resistance']} | Entry>{lv['entry']} | SL={lv['sl']} | Target={lv['target']}",
        f"Position Size: Capital={int(capital)} | Risk={risk_percent}% (₹{int(risk_rupees)}) | Qty≈{qty}",
        f"Check: {cnote}",
        "Rule: Enter only on breakout close + follow-through candle.",
    ])

    send_telegram(msg)
    state["last_sent_date"] = today
    state["last_symbol"] = sym
    save_state(state)
    print(f"Sent daily idea: {sym}")


if __name__ == "__main__":
    main()
