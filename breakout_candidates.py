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
SEEN_FILE = os.path.join(BASE_DIR, "seen_breakout_candidates.txt")
WATCH_FILE = os.path.join(BASE_DIR, "breakout_watchlist.json")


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
    syms = set()
    for row in reader:
        s = (row.get("Symbol") or "").upper().strip()
        if s:
            syms.add(s)
    return syms


def extract_lines(url: str) -> list[str]:
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    chunks = re.split(r"(?<=[.!?])\s+", text)
    out = []
    for c in chunks:
        if 40 <= len(c) <= 260 and re.search(r"(share|stock|order|contract|approval|ban|focus|breakout|upgrade|downgrade)", c, re.I):
            out.append(c)
    return out[:300]


def impact_score(line: str) -> int:
    t = line.lower()
    pos = ["contract", "order", "approval", "wins", "win", "partnership", "upgrade", "breakout", "surge", "record", "deal", "buy"]
    neg = ["ban", "debar", "downgrade", "fall", "decline", "loss", "warning", "miss", "sell"]
    return sum(1 for w in pos if w in t) - sum(1 for w in neg if w in t)


def extract_symbol(line: str, symbols: set[str]) -> str | None:
    u = line.upper()
    # exact token match first
    tokens = re.findall(r"[A-Z0-9&\-\.]+", u)
    for tok in tokens:
        tok = tok.replace(".NS", "")
        if tok in symbols:
            return tok
    # heuristic from "XYZ shares"
    m = re.match(r"([A-Za-z0-9&\-\. ]+?)\s+(shares?|stock)\b", line, flags=re.I)
    if m:
        name = m.group(1).strip().upper()
        for s in symbols:
            if s in name:
                return s
    return None


def fetch_nse_quote_snapshot(symbol: str) -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}",
        "Accept-Language": "en-US,en;q=0.9",
    }
    out = {"pchange": None, "last_price": None, "volume": None, "buy_sell_ratio": None}
    try:
        q = requests.get(f"https://www.nseindia.com/api/quote-equity?symbol={symbol}", headers=headers, timeout=15).json()
        pinfo = q.get("priceInfo", {})
        out["pchange"] = pinfo.get("pChange")
        out["last_price"] = pinfo.get("lastPrice")
    except Exception:
        pass

    try:
        t = requests.get(
            f"https://www.nseindia.com/api/quote-equity?symbol={symbol}&section=trade_info",
            headers=headers,
            timeout=15,
        ).json()
        md = t.get("marketDeptOrderBook", {})
        ti = md.get("tradeInfo", {})
        out["volume"] = ti.get("totalTradedVolume")
        bq = md.get("totalBuyQuantity")
        sq = md.get("totalSellQuantity")
        if isinstance(bq, (int, float)) and isinstance(sq, (int, float)) and sq > 0:
            out["buy_sell_ratio"] = bq / sq
    except Exception:
        pass

    return out


def confirmation_score(snap: dict) -> tuple[int, str]:
    score = 0
    notes = []
    pch = snap.get("pchange")
    bsr = snap.get("buy_sell_ratio")
    vol = snap.get("volume")

    if isinstance(pch, (int, float)):
        if pch >= 1.2:
            score += 2
            notes.append("price momentum strong")
        elif pch >= 0.5:
            score += 1
            notes.append("price momentum mild")

    if isinstance(bsr, (int, float)) and bsr >= 1.1:
        score += 1
        notes.append("buy qty > sell qty")

    if isinstance(vol, (int, float)) and vol >= 5:
        score += 1
        notes.append("healthy traded volume")

    if not notes:
        notes.append("price/volume confirmation pending")

    return score, ", ".join(notes)


def fetch_history_yahoo(symbol: str, days: int = 60) -> list[dict]:
    """Return list of candles: [{high, low, close}] from Yahoo chart API."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}.NS?range=6mo&interval=1d"
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        r.raise_for_status()
        d = r.json()
        result = d.get("chart", {}).get("result")
        if not result:
            return []
        q = result[0].get("indicators", {}).get("quote", [{}])[0]
        highs = q.get("high", [])
        lows = q.get("low", [])
        closes = q.get("close", [])
        candles = []
        for h, l, c in zip(highs, lows, closes):
            if h is None or l is None or c is None:
                continue
            candles.append({"high": float(h), "low": float(l), "close": float(c)})
        return candles[-days:]
    except Exception:
        return []


def calc_levels(candles: list[dict]) -> dict:
    """Simple breakout levels from recent candles."""
    if len(candles) < 25:
        return {"entry": None, "sl": None, "target": None, "resistance": None}

    # Use prior 20 candles for resistance (exclude latest candle)
    recent = candles[-21:-1]
    resistance = max(c["high"] for c in recent)
    swing_low = min(c["low"] for c in candles[-10:])

    # Entry as tiny buffer above resistance
    entry = round(resistance * 1.002, 2)
    sl = round(swing_low, 2)
    risk = entry - sl
    if risk <= 0:
        return {"entry": None, "sl": None, "target": None, "resistance": round(resistance, 2)}

    # 2R target for swing template
    target = round(entry + (2 * risk), 2)
    return {
        "entry": entry,
        "sl": sl,
        "target": target,
        "resistance": round(resistance, 2),
    }


def load_seen() -> set[str]:
    if not os.path.exists(SEEN_FILE):
        return set()
    return set(x.strip() for x in open(SEEN_FILE, "r", encoding="utf-8") if x.strip())


def save_seen(items: set[str]):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        for x in sorted(items):
            f.write(x + "\n")


def save_watchlist(candidates: list[dict]):
    payload = {
        "updated_at": datetime.now(UTC).isoformat(),
        "candidates": candidates,
    }
    json.dump(payload, open(WATCH_FILE, "w", encoding="utf-8"), indent=2)


def main():
    load_env(ENV_FILE)
    symbols = get_nifty500_symbols()
    seen = load_seen()
    capital = float(os.getenv("CAPITAL", "100000"))
    risk_percent = float(os.getenv("RISK_PERCENT", "1.5"))

    sources = [
        ("Moneycontrol", "https://www.moneycontrol.com/news/business/markets/"),
        ("ET", "https://economictimes.indiatimes.com/markets/stocks/news"),
    ]

    by_symbol: dict[str, dict] = {}

    for src, url in sources:
        try:
            lines = extract_lines(url)
        except Exception:
            continue
        for line in lines:
            sym = extract_symbol(line, symbols)
            if not sym:
                continue
            key = f"{src}|{sym}|{line[:140]}"
            if key in seen:
                continue
            sc = impact_score(line)
            if sym not in by_symbol:
                by_symbol[sym] = {"score": 0, "reasons": [], "seen_keys": []}
            by_symbol[sym]["score"] += sc
            if len(by_symbol[sym]["reasons"]) < 2:
                by_symbol[sym]["reasons"].append(f"[{src}] {line[:140]}")
            by_symbol[sym]["seen_keys"].append(key)

    ranked = sorted(by_symbol.items(), key=lambda x: x[1]["score"], reverse=True)
    ranked = [x for x in ranked if x[1]["score"] > 0][:7]

    if not ranked:
        print("No breakout candidates from fresh news.")
        return

    enriched = []
    for sym, data in ranked:
        snap = fetch_nse_quote_snapshot(sym)
        cscore, cnote = confirmation_score(snap)
        total = data["score"] + cscore
        enriched.append((sym, data, snap, total, cnote))

    enriched.sort(key=lambda x: x[3], reverse=True)
    top = enriched[:5]

    now = datetime.now(UTC).strftime("%d %b %H:%M UTC")
    msg = ["🚀 Nifty500 Breakout Candidates (News + Price/Volume)", f"🕒 {now}", ""]
    tracked = []
    for i, (sym, data, snap, total, cnote) in enumerate(top, 1):
        pch = snap.get("pchange")
        ltp = snap.get("last_price")
        bsr = snap.get("buy_sell_ratio")
        vol = snap.get("volume")
        levels = calc_levels(fetch_history_yahoo(sym))

        msg.append(f"{i}) {sym} | Confidence: {total}/10")
        reason = data['reasons'][0] if data['reasons'] else "Fresh positive headline flow"
        msg.append(f"   News: {reason}")
        msg.append(
            f"   Market: LTP={ltp if ltp is not None else 'NA'} | %Chg={round(float(pch),2) if isinstance(pch,(int,float)) else 'NA'} | "
            f"Vol={vol if vol is not None else 'NA'} | B/S={round(float(bsr),2) if isinstance(bsr,(int,float)) else 'NA'}"
        )
        msg.append(f"   Check: {cnote}")

        if levels['entry'] is not None:
            msg.append(
                f"   Levels: R={levels['resistance']} | Entry>{levels['entry']} | SL={levels['sl']} | T1={levels['target']}"
            )
            risk_per_share = levels['entry'] - levels['sl']
            risk_rupees = capital * (risk_percent / 100.0)
            qty = int(risk_rupees // risk_per_share) if risk_per_share > 0 else 0
            msg.append(f"   Size: Capital={int(capital)} | Risk={risk_percent}% (₹{int(risk_rupees)}) | Qty≈{qty}")
            tracked.append({
                "symbol": sym,
                "entry": levels["entry"],
                "sl": levels["sl"],
                "target": levels["target"],
                "resistance": levels["resistance"],
                "confidence": total,
            })
        else:
            msg.append("   Levels: NA (insufficient/unclear candle structure)")

        msg.append("   Action: Enter only on breakout close + next-candle follow-through")
        msg.append("")

    send_telegram("\n".join(msg).strip())
    save_watchlist(tracked)

    for _, data in ranked:
        for k in data["seen_keys"]:
            seen.add(k)
    save_seen(seen)
    print(f"Sent {len(ranked)} candidates")


if __name__ == "__main__":
    main()
