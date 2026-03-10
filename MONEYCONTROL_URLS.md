# Moneycontrol URL Map (v1)

Purpose: central reference of Moneycontrol endpoints/pages used in this automation stack, with expected use and reliability notes.

## Auth / Entitlement

1. **Entitlement API**
   - URL: `https://www.moneycontrol.com/monitoring/mc_user_entitlements.php?user_token=<TOKEN>&classic=true`
   - Functionality: validates user token and returns active products/entitlements.
   - Used for: login-health check before premium-dependent scraping.
   - Current status: ✅ works from VPS.

---

## Core Market News Feeds

2. **Markets News**
   - URL: `https://www.moneycontrol.com/news/business/markets/`
   - Functionality: broad India market headlines and stock-impact stories.
   - Used for: Nifty500 impact digest + breakout news scoring.
   - Current status: ✅ stable.

3. **Pro Top Stories**
   - URL: `https://www.moneycontrol.com/pro-top-stories`
   - Functionality: premium/top stories page.
   - Used for: optional premium signal/news enrichment.
   - Current status: ✅ page reachable.

---

## Earnings / Results Tracking

4. **Earnings Page**
   - URL: `https://www.moneycontrol.com/markets/earnings/`
   - Functionality: earnings-related schedule/cards.
   - Used for: hourly earnings alerts and daily summary.
   - Current status: ⚠️ reachable but may show login-wall behavior in some requests.

5. **Results Page**
   - URL: `https://www.moneycontrol.com/stocks/results/`
   - Functionality: results-related updates/listing.
   - Used for: hourly results alerts and daily summary.
   - Current status: ⚠️ intermittent/503 in VPS server-mode.

---

## Momentum / Market Stats

6. **Top Gainers (NSE)**
   - URL: `https://www.moneycontrol.com/stocks/market-stats/top-gainers-nse/`
   - Functionality: current NSE top gainers with price and change metrics.
   - Used for: potential momentum confirmation in breakout workflow.
   - Current status: ✅ accessible and parseable.

---

## Account / Personalized Pages

7. **Portfolio**
   - URL: `https://www.moneycontrol.com/portfolio`
   - Functionality: user portfolio dashboard.
   - Used for: (planned) account-level holdings/risk-aware signal context.
   - Current status: ❌ 503 from headless VPS requests.

8. **Watchlist**
   - URL: `https://www.moneycontrol.com/portfolio/watchlist`
   - Functionality: user watchlist page.
   - Used for: (planned) personalized symbol filtering.
   - Current status: ❌ 503 from headless VPS requests.

---

## Practical Notes

- Keep `MC_USER_TOKEN` in local `.env` only.
- Do not paste full cookies/tokens in chat/logs.
- For portfolio/watchlist reliability, use authenticated browser session relay (desktop Chrome attach flow) or exported browser storage state.

---

## Current Automation Mapping

- `bot.py`
  - uses Entitlement API + Earnings/Results pages.
- `nifty500_digest.py`
  - uses Markets News page.
- `breakout_candidates.py`
  - uses Markets News (+ ET source) and can be extended with Top Gainers.
