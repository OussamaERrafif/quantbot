# 02 — UX Audit, UI Improvement Roadmap & Wireframes

Reference bar: Bloomberg Terminal (density + command speed), TradingView
(charting + approachability), Interactive Brokers (order workflow rigor).
QuantBot's pre-audit UI was a competent single-page "terminal" pastiche; the
redesign turns it into a coherent product with room for three personas.

---

## 1. UX audit of the pre-redesign UI

### Screens/flows inventory
1. **Live Market** (quotes table, chart, news, positions, executions)
2. **Workflow** (single-symbol pipeline run)
3. **Universe** (cross-sectional run)
4. **System** (introspection)
5. **Raw** (JSON dump)
6. CLI TUI (`terminal live`) — out of scope here but shares the data layer.

### Findings

| # | Issue | Severity | Resolution |
|---|---|---|---|
| U1 | **No trading intelligence surface** — the UI showed *data* (quotes/news) and *research* (backtests) but nothing answered "what should I look at right now?" | Critical | **Fixed Phase 1**: Scanner + Insights tabs |
| U2 | **Dark-only theme**, low-contrast muted text (#71808f on #07090c ≈ 4.3:1) borderline for small text | High | **Fixed Phase 1**: full light theme + `--muted` darkened in light mode; theme persisted |
| U3 | **Tabs were `<div>`s** — no keyboard access, no ARIA roles, no focus states | High | **Fixed Phase 1**: `<button role="tab">`, `aria-selected`, `:focus-visible` outline |
| U4 | Market status showed **only NYSE** — meaningless for the Moroccan focus | High | **Fixed Phase 1**: dual US + Casablanca status chips from `/api/markets` |
| U5 | Unescaped vendor strings in `innerHTML` (also a security issue, S2) | High | **Fixed Phase 1**: `esc()` everywhere |
| U6 | No responsive behavior below ~700 px; tables overflowed the viewport | Medium | **Fixed Phase 1**: `scroll-x` wrappers, grid collapse, compact paddings |
| U7 | Watchlist edit is modal-free but destructive (typo wipes list); no per-symbol add/remove | Medium | Phase 2: chip-based watchlist editor with validation + undo |
| U8 | "Raw" tab is developer-facing noise for most users | Low | Keep, but move under System in Phase 2 persona work |
| U9 | No onboarding: empty states reference CLI commands (good) but there's no first-run tour or persona selection | Medium | Phase 2 (see §3) |
| U10 | Performance perception: full-table re-render every 12 s causes text flicker & lost text selection | Medium | Phase 2: diff-based cell updates + change flash animation |
| U11 | No alerts/notifications despite live data | High | Phase 2: alert center (price/level/insight triggers) |
| U12 | Blink animation ignores `prefers-reduced-motion` | Low | **Fixed Phase 1** |

---

## 2. Design system (Phase 1, shipped)

- **Tokens**: all colors are CSS custom properties; dark (default) and light
  themes; single accent (amber) reserved for interactive/brand, semantic
  green/red strictly for direction/PnL.
- **Type**: monospace for numerics/tables (alignment), 10–13 px scale with
  uppercase micro-labels — Bloomberg-dense but consistent.
- **Components**: card, stat tile, badge (direction/risk/status), score meter,
  insight card, heatmap tile, chip. All reusable via plain classes.
- **Accessibility**: ARIA tablist, aria-pressed toggles, aria-labels on inputs
  and meters, focus-visible outlines, reduced-motion support, contrast-checked
  palettes in both themes.

## 3. Information architecture (target)

```
QuantBot
├── Live Market      (monitor: quotes · chart · heatmap · news · positions)
├── Scanner          (day / swing setups, ranked, with trade plans)
├── Insights         (AI-ranked opportunities with explanations)
├── Morocco          (BVC clock · universe · sectors · calendar)   ← grows into a full workspace
├── Workflow / Universe  (research: backtests + walk-forward)
└── System           (config, strategies, risk limits, raw JSON)
```

Phase 2 reorganizes by persona (selected at first run, switchable):
- **Beginner**: Live + Insights only; educational tooltips on every metric
  ("What is ADX?"); guided "paper trade this plan" flow; simplified language.
- **Active trader**: Scanner defaults, alert center, hotkeys (`/` symbol
  search, `1-8` tab jump), density toggle, multi-chart grid.
- **Professional**: Workflow/Universe research tools, portfolio analytics
  (`/api/analytics` already live), exports (CSV), correlation matrix, custom
  dashboard layout (drag-to-arrange cards, persisted server-side).

## 4. Wireframes

### 4.1 Scanner (shipped)
```
┌──────────────────────────────────────────────────────────────────┐
│ [symbols input                  ] [DAY][SWING]          [SCAN]   │
├──────────────────────────────────────────────────────────────────┤
│ DAY-TRADE SCANNER               actionable setups first          │
│ TICKER  DIR    SCORE      ENTRY   STOP    TARGET  R:R  DRIVERS   │
│ NVDA   [LONG] ▓▓▓▓▓░ 72   181.2   176.9   194.1   2.8  breakout +│
│ TSLA   [SHORT]▓▓▓░░░ 48   244.0   251.2   229.7   2.0  gap fade  │
│ SPY    [FLAT] ░░░░░░  8     —       —       —      —      —      │
└──────────────────────────────────────────────────────────────────┘
```

### 4.2 Insight card (shipped)
```
┌─ green left border ──────────────────────────────────────────────┐
│ [LONG] [MEDIUM RISK]  NVDA: long day-trade setup (breakout-led), │
│                       score 72/100          ▓▓▓▓▓░ 72 · conf 80% │
│ 4 of 5 day-trading components agree on long. Leading driver:     │
│ breakout. Plan is ATR-based with 2.8:1 reward-to-risk.           │
│ (breakout=+0.71) (momentum=+0.44) (volume_surge=+0.38)           │
│ ENTRY 181.20   STOP 176.90   TARGET 194.10   R:R 2.8   INTRADAY  │
└──────────────────────────────────────────────────────────────────┘
```

### 4.3 Morocco workspace (shipped v1 → target v2)
```
v1 (now)                              v2 (with BVC price feed)
┌───────────────┬─────────────┐       ┌────────────┬──────────────┐
│ BVC status    │ Sector map  │       │ MASI chart │ Top gainers  │
│ session/clock │ tiles       │       │ + MSI20    │ Top losers   │
├───────────────┴─────────────┤       ├────────────┼──────────────┤
│ Equity universe (sortable)  │       │ Sector     │ Liquidity    │
├─────────────────────────────┤       │ heatmap %  │ monitor      │
│ 2026 holiday calendar       │       ├────────────┴──────────────┤
└─────────────────────────────┘       │ Corporate actions · news  │
                                      └───────────────────────────┘
```

### 4.4 Alert center (Phase 2)
```
┌ ALERTS (3) ────────────────────────────────┐
│ ● IAM crossed above 104.50 (resistance)    │
│ ● Volume surge 3.2x on ATW                 │
│ ● Insight: MNG swing setup score 81        │
│ [+ NEW ALERT: symbol · condition · channel]│
└────────────────────────────────────────────┘
```

## 5. Roadmap recommendations (each with full rubric)

| Rec | Current issue | Proposed solution | Impact | Complexity | Biz value | Priority |
|---|---|---|---|---|---|---|
| Diff-based table updates + change flash | Full re-render flicker (U10) | Keyed row updates; flash cell green/red on change | Perceived "live terminal" feel | Low | Medium | High |
| Alert center | No push awareness (U11) | Server-evaluated alert rules + browser notifications; insight-triggered alerts | Retention driver for active traders | Medium | High | High |
| Watchlist chips + symbol search | U7 | Typeahead over US + BVC catalogs (catalog API exists) | Fewer errors, discoverability of Moroccan names | Low | Medium | High |
| Persona onboarding | U9 | 3-choice first-run + persisted layout presets | Serves beginner→pro spectrum | Medium | High | Medium |
| Dashboard customization | Fixed layout | Draggable card grid, saved per user (needs auth) | Pro stickiness | Medium-High | Medium | Medium |
| Command palette (Ctrl-K) | Mouse-only nav | Fuzzy actions: symbols, tabs, runs — Bloomberg-style speed | Power-user speed | Medium | Medium | Medium |
| Multi-timeframe chart layout | Single chart | 2×2 synced charts, indicator overlays (EMA/RSI/vol profile) | TradingView-class analysis | High | High | Medium |
| i18n (FR first, AR/RTL later) | English-only | Externalize strings; French is the Moroccan finance lingua franca | Moroccan market credibility | Medium | High (local) | High (Phase 3) |
| Mobile PWA pass | Usable but cramped | Bottom-tab nav under 700 px, installable PWA, quote-first view | Mobile monitoring use case | Medium | Medium | Low-Medium |
