# Moneycontrol Earnings/Results Telegram Alert (Hourly)

MVP pipeline for:
- Pulling Moneycontrol Earnings + Results pages
- Parsing upcoming/recent events
- Sending deduplicated alerts to Telegram

## 1) Setup

```bash
cd trading/mc_earnings_alert
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env
```

Fill `.env` with your Telegram values.

## 2) Login session capture (one-time)

```bash
python session_login.py
```

This opens Chromium. Login to Moneycontrol manually, then press Enter in terminal.
It saves `storage_state.json` locally.

## 3) Dry-run parser

```bash
python bot.py --dry-run
```

## 4) Live send to Telegram

```bash
python bot.py
```

## 5) Run hourly with cron (system)

```bash
crontab -e
```

Add:

```cron
0 * * * * cd /root/.openclaw/workspace/trading/mc_earnings_alert && /root/.openclaw/workspace/trading/mc_earnings_alert/.venv/bin/python bot.py >> /root/.openclaw/workspace/trading/mc_earnings_alert/bot.log 2>&1
```

---

## Notes
- This script uses website HTML; parser may need tweaks if Moneycontrol changes layout.
- For execution-critical price data, use broker/exchange API instead of website parsing.
