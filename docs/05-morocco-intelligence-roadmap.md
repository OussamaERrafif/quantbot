# 05 — Moroccan Market Intelligence Roadmap

Goal: make QuantBot the best analytical tool for the **Bourse de Casablanca
(BVC)** — an under-served market with ~75 listed companies, ~MAD 700bn market
cap, low retail tooling penetration, and almost no modern scanner/insight
products — while every layer stays venue-generic for international expansion.

## Phase 1 — shipped

- `markets.casablanca`: venue clock (Africa/Casablanca; 09:30–15:20 continuous,
  15:20–15:30 closing auction, trading-at-last), 2026 holiday calendar (civil +
  expected Islamic observations, flagged as observation-dependent), curated
  ~50-name instrument catalog with local sector classification, MASI/MSI20/ESG
  indices.
- API: `/api/morocco/universe`, `/api/morocco/calendar`, `/api/markets` (dual
  US/BVC status). Dashboard Morocco tab: session clock, sector map, universe
  table, holiday calendar.
- Sector map plugs directly into the existing `max_sector_exposure` portfolio
  cap and the heatmap endpoint — Moroccan risk management works the moment
  prices flow.

## Phase 2 — BVC market data (the critical unlock)

| Rec | Detail | Complexity | Priority |
|---|---|---|---|
| BVC price provider | No free real-time API exists. Options, in order: (a) **official BVC market-data subscription** (delayed 15-min feed is fine for v1 and cheap; the exchange sells EOD/delayed files), (b) licensed redistributors (Refinitiv/SIX — expensive), (c) EOD scrape of published official quotes (fragile, legal review required — last resort only). Implement as `CasablancaProvider` behind the R1 protocol; store EOD bars locally so history accumulates from day one. | Medium (integration) + commercial step | **Critical** |
| MASI/MSI20 index series | Same feed; powers Morocco tab charts, breadth, and relative-strength vs index for every equity | Low (once feed exists) | Critical |
| Currency handling | MAD-denominated books: tag prices/PnL with venue currency (already on `MarketVenue`); FX pair USD/MAD & EUR/MAD from Bank Al-Maghrib reference rates for multi-currency portfolios | Low | High |
| Historical backfill | Buy/collect ≥5 y EOD history for the universe → enables walk-forward validation of Moroccan strategies immediately | Low | High |

## Phase 3 — Moroccan intelligence features

| Feature | Design | Priority |
|---|---|---|
| Local scanners | Reuse day/swing/insights engines unchanged on BVC frames; add **liquidity gate** (min average daily traded value in MAD) because many BVC names trade thinly — a scanner that ignores liquidity produces untradeable plans | Critical (with feed) |
| Top gainers/losers & sector heatmap | `/api/heatmap` already sector-aware; add `/api/morocco/movers` ranked by %change and traded value | High |
| Liquidity analysis | Rolling ADV, spread proxy (high-low/close), zero-volume-day share; badge each instrument `liquid / medium / thin`; feed position-sizing caps | High |
| Market calendar v2 | ✅ Ramadan 2026 expected shortened session is modeled and exposed via `/api/morocco/calendar`; remaining: earnings season windows, AGM/dividend dates | High |
| Corporate actions tracker | Dividends (ex-date, amount, yield), splits, capital increases from official BVC/AMMC publications; overlay on charts and insights | High |
| Central-bank & macro | ✅ `markets/macro.py`: BAM Council calendar (expected quarterly dates), policy-rate history with easing/tightening regime tag, seeded BAM/HCP indicators (each with `as_of` + `source`); served via `/api/morocco/macro` and a macro card on the Morocco tab. Remaining: fetch live values from BAM/HCP open data instead of the maintained seed | Medium |
| Moroccan news & sentiment | ✅ French financial lexicon shipped in `sentiment.py` (heuristic language detection, accent-aware tokenizer, elision handling); ✅ `MoroccanNewsProvider` ingests configurable press RSS feeds (`QB_MOROCCO_NEWS_FEEDS`: Boursenews, Médias24, LeBoursier) and tags headlines with BVC tickers via a catalog alias matcher; merged into `/api/news` when Moroccan symbols are requested. Remaining: Arabic (needs different tokenizer/model — consider CamemBERT/AraBERT via the `ml` extra) | High (FR ✅) / Medium (AR) |
| Earnings intelligence | Semi-annual (not quarterly) reporting in Morocco: parse AMMC/company communiqués for revenue/net income deltas; insight: "results due", "beat/miss vs prior period" | Medium |
| ETF/OPCVM coverage | Casablanca lists few ETFs; OPCVM (mutual funds) NAVs are published by ASFIM — weekly NAV tracking for the investor persona | Low-Medium |

## Phase 4 — trust, compliance, distribution

- **Regulatory posture**: analytics/decision-support avoids AMMC licensing
  obligations that brokerage/advice trigger; add disclaimers ("not investment
  advice") to scanner/insight surfaces (partially done), get legal review
  before any auto-execution against a Moroccan broker.
- **Broker integrations**: no Alpaca equivalent exists; Moroccan brokers
  (Attijari Intermédiation, BMCE Capital Bourse, CDG Capital Bourse…) have no
  public APIs — near-term product is *intelligence + manual execution*, with
  the paper broker simulating BVC fills (T+2/T+3 settlement, price-limit
  bands ±10% static thresholds should be modeled).
- **Localization**: first bilingual Morocco tab labels and MAD formatting
  (`1 234,56 MAD`) are shipped; remaining work is broader French UI coverage
  outside the Morocco surfaces. Africa/Casablanca-first clocks are active.
- **International expansion template**: everything above is expressed through
  `MarketVenue` + provider protocol + instrument catalog — adding Tunis (BVMT),
  Egypt (EGX), or Nigeria (NGX) is a data problem, not an architecture problem.

## Sequencing & dependencies

```
BVC data feed (2a) ──► historical backfill ──► scanners/movers/liquidity
        │                                      │
        ├──► MASI charts & breadth             ├──► Moroccan walk-forward research
        └──► corporate actions ──► event-aware insights
French sentiment lexicon (independent, can start now)
Ramadan session support (independent, calendar-only)
```

The single highest-leverage action in the entire program: **secure the BVC
data feed.** Everything else in this roadmap is engineering that the Phase-1
architecture already anticipates.
