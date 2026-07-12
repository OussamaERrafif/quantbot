# QuantBot — Platform Audit & Redesign Documentation

Deliverables from the full end-to-end audit, redesign, and refactor initiative
(2026-07). The goal: evolve QuantBot into a professional-grade trading and
market-intelligence platform focused on Moroccan financial markets while
staying scalable for international expansion.

| Doc | Covers |
|---|---|
| [01-application-audit.md](01-application-audit.md) | Complete application audit · technical architecture review · security assessment |
| [02-ux-redesign.md](02-ux-redesign.md) | UX audit · UI improvement roadmap · wireframes for redesigned screens |
| [03-refactoring-and-performance.md](03-refactoring-and-performance.md) | Refactoring plan · database optimization plan · performance optimization plan |
| [04-trading-strategy-framework.md](04-trading-strategy-framework.md) | Trading strategy framework · new feature recommendations · AI insights design |
| [05-morocco-intelligence-roadmap.md](05-morocco-intelligence-roadmap.md) | Moroccan market intelligence roadmap (data, features, compliance) |
| [06-implementation-roadmap.md](06-implementation-roadmap.md) | Prioritized implementation roadmap across all workstreams |
| [07-ops-runbook.md](07-ops-runbook.md) | Operations: auth setup, monitoring endpoints, backup/restore, cache tuning |

## What shipped alongside these docs (Phase 1)

- `quantbot.markets` — venue-aware market clocks (NYSE/Nasdaq + Bourse de
  Casablanca), BVC holiday calendar, curated Moroccan instrument catalog with
  sector classification.
- `quantbot.intelligence` — day-trading suite (gap / breakout / volume surge /
  momentum / reversal with ATR trade plans), swing scanner (EMA trend + ADX +
  support/resistance), the `InsightEngine` (ranked, explainable opportunities
  with confidence, risk level, and trade plans), and portfolio analytics.
- New API endpoints: `/api/scanner`, `/api/insights`, `/api/heatmap`,
  `/api/analytics`, `/api/markets`, `/api/morocco/universe`, `/api/morocco/calendar`.
- Redesigned dashboard: light/dark themes, Scanner / Insights / Morocco tabs,
  watchlist heatmap, dual-market status header, accessibility (ARIA tabs,
  focus states, reduced-motion), HTML-escaping of all API-derived strings.
- `quantbot scan` CLI command and 27 new tests (71 total, all green).

Every recommendation in these docs carries: **current issue, proposed
solution, expected impact, implementation complexity, business value, and
priority (Critical / High / Medium / Low)**.
