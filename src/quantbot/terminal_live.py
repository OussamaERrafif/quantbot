"""Bloomberg-style live terminal: auto-refreshing quotes, chart, news, executions.

Launch with:  quantbot terminal live SPY QQQ AAPL --interval 15
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any, cast

from rich import box
from rich.align import Align
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .app import QuantBotApp
from .live import LiveDataService

AMBER = "bold orange1"
DIM = "grey50"
SPARK_CHARS = "▁▂▃▄▅▆▇█"

NEWS_REFRESH_EVERY = 4  # fetch news every N quote refreshes


def sparkline(values: list[float], width: int = 18) -> str:
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return "·" * width
    step = max(1, len(values) // width)
    sampled = values[::step][-width:]
    lo, hi = min(sampled), max(sampled)
    span = (hi - lo) or 1.0
    return "".join(SPARK_CHARS[int((v - lo) / span * (len(SPARK_CHARS) - 1))] for v in sampled)


def block_chart(values: list[float], width: int, height: int) -> list[str]:
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return ["  awaiting data..."]
    step = max(1, len(values) // width)
    cols = values[::step][-width:]
    lo, hi = min(cols), max(cols)
    span = (hi - lo) or 1.0
    levels = [(v - lo) / span * height for v in cols]
    rows: list[str] = []
    for row in range(height, 0, -1):
        line = ""
        for level in levels:
            if level >= row:
                line += "█"
            elif level >= row - 0.5:
                line += "▄"
            else:
                line += " "
        rows.append(line)
    return rows


def candle_chart(points: list[dict[str, Any]], width: int, height: int) -> Text | None:
    """Render OHLC bars as a plotext candlestick chart, or None if not possible."""
    try:
        import plotext as plt
    except ImportError:
        return None

    bars = [p for p in points if all(p.get(k) is not None for k in ("o", "h", "l", "c", "t"))]
    if len(bars) < 2 or width < 25 or height < 6:
        return None

    def to_form(stamp: str) -> str:
        # '2026-06-11 11:20:00-04:00' -> '11/06/2026 11:20'; a date-only input
        # form would put plotext's epoch before 1970, which breaks on Windows
        date, clock = stamp[:10], stamp[11:16] or "00:00"
        year, month, day = date.split("-")
        return f"{day}/{month}/{year} {clock}"

    try:
        plt.clear_figure()
        plt.theme("pro")
        plt.date_form("d/m/Y H:M", "H:M")
        plt.plotsize(width, height)
        plt.candlestick(
            [to_form(p["t"]) for p in bars],
            {
                "Open": [p["o"] for p in bars],
                "High": [p["h"] for p in bars],
                "Low": [p["l"] for p in bars],
                "Close": [p["c"] for p in bars],
            },
        )
        rendered = plt.build()
        plt.clear_figure()
    except Exception:
        return None
    return Text.from_ansi(rendered)


def fmt(value: Any, pattern: str = "{:,.2f}", fallback: str = "—") -> str:
    if value is None:
        return fallback
    try:
        return pattern.format(value)
    except (ValueError, TypeError):
        return fallback


def change_text(change: float | None, change_pct: float | None) -> Text:
    if change is None or change_pct is None:
        return Text("—", style=DIM)
    style = "bold green3" if change >= 0 else "bold red1"
    arrow = "▲" if change >= 0 else "▼"
    return Text(f"{arrow} {change:+,.2f} ({change_pct:+.2f}%)", style=style)


class BloombergTerminal:
    def __init__(self, app: QuantBotApp, symbols: list[str], interval: int = 15) -> None:
        self.app = app
        self.symbols = [s.upper() for s in symbols]
        self.interval = max(5, interval)
        self.service = LiveDataService(app.settings, repository=app.repository)
        self.positions: list[dict[str, Any]] = []
        self.portfolio: dict[str, Any] | None = None
        self.console = Console()
        self.quotes: list[dict[str, Any]] = []
        self.news: dict[str, Any] = {"source": "—", "items": []}
        self.executions: dict[str, Any] = {"source": "—", "orders": []}
        self.status: dict[str, Any] = {}
        self.chart_data: dict[str, Any] | None = None
        self.chart_index = 0
        self.tick = 0
        self.last_fetch: datetime | None = None
        self.fetch_error: str | None = None

    # ---------------------------------------------------------------- data

    def fetch(self) -> None:
        self.fetch_error = None
        try:
            self.status = self.service.market_status()
            self.quotes = self.service.get_quotes(self.symbols)
            self.executions = self.service.get_executions(limit=15)
            self._fetch_positions()
            if self.tick % NEWS_REFRESH_EVERY == 0:
                self.news = self.service.get_news(self.symbols, limit=12)
            self.last_fetch = datetime.now()
        except Exception as exc:
            self.fetch_error = str(exc)
        self.tick += 1
        self.chart_index = self.tick % max(1, len(self.symbols))
        try:
            chart_symbol = self.symbols[self.chart_index % len(self.symbols)]
            self.chart_data = self.service.get_intraday(chart_symbol, period="1d", interval="5m")
        except Exception:
            self.chart_data = None

    def _fetch_positions(self) -> None:
        try:
            self.app.repository.create_schema()
            rows = self.app.repository.list_positions()
            quote_prices = {q["symbol"]: q.get("last") for q in self.quotes if not q.get("error")}
            extra = [str(r["symbol"]) for r in rows if r["symbol"] not in quote_prices]
            if extra:
                for q in self.service.get_quotes(extra):
                    if not q.get("error"):
                        quote_prices[q["symbol"]] = q.get("last")
            for row in rows:
                last = quote_prices.get(row["symbol"])
                row["last"] = last
                qty = float(cast(Any, row["quantity"]))
                avg = float(cast(Any, row["avg_price"]))
                row["unrealized_pnl"] = (float(cast(Any, last)) - avg) * qty if last else None
            self.positions = rows
            state = self.app.state_store.load_portfolio_state()
            self.portfolio = {
                "cash": state.cash, "equity": state.equity,
                "exposure": state.exposure, "drawdown": state.drawdown,
            } if state else None
        except Exception:
            self.positions = []

    # ---------------------------------------------------------------- panels

    def header(self) -> Panel:
        status = self.status.get("status", "…")
        status_style = {
            "open": "bold green3",
            "pre-market": "bold yellow3",
            "after-hours": "bold yellow3",
        }.get(status, "bold red1")

        line = Text()
        line.append(" QUANTBOT TERMINAL ", style="black on orange1")
        line.append("  ")
        line.append(f"{self.status.get('exchange', 'NYSE/Nasdaq')} ", style=DIM)
        line.append(f" {status.upper()} ", style=status_style)
        line.append("   NY ", style=DIM)
        line.append(self.status.get("ny_time", "—"), style="bold white")
        line.append("   LOCAL ", style=DIM)
        line.append(datetime.now().strftime("%H:%M:%S"), style="bold white")
        if self.last_fetch:
            line.append("   UPDATED ", style=DIM)
            line.append(self.last_fetch.strftime("%H:%M:%S"), style="orange1")
        if self.fetch_error:
            line.append(f"   FEED ERROR: {self.fetch_error[:60]}", style="bold red1")
        return Panel(Align.center(line), box=box.HEAVY, style="orange1", padding=(0, 1))

    def watchlist(self) -> Panel:
        table = Table(box=box.SIMPLE_HEAVY, expand=True, padding=(0, 1), header_style=AMBER)
        for col, justify in (
            ("TICKER", "left"), ("LAST", "right"), ("CHANGE", "right"),
            ("HIGH", "right"), ("LOW", "right"),
            ("VOLUME", "right"), ("INTRADAY", "left"),
        ):
            table.add_column(col, justify=cast(Any, justify), no_wrap=True)

        for quote in self.quotes:
            if quote.get("error"):
                table.add_row(
                    Text(quote["symbol"], style="bold white"),
                    Text("error", style="red1"), "", "", "", "",
                    Text(str(quote["error"])[:24], style=DIM),
                )
                continue
            up = (quote.get("change") or 0) >= 0
            spark_style = "green3" if up else "red1"
            table.add_row(
                Text(quote["symbol"], style="bold white"),
                Text(fmt(quote.get("last")), style="bold orange1"),
                change_text(quote.get("change"), quote.get("change_pct")),
                fmt(quote.get("high")),
                fmt(quote.get("low")),
                fmt(quote.get("volume"), "{:,.0f}"),
                Text(sparkline(quote.get("spark", []), width=14), style=spark_style),
            )
        return Panel(table, title="[bold orange1] MARKET MONITOR [/]", box=box.HEAVY, border_style="grey35")

    def chart(self) -> Panel:
        if not self.quotes:
            return Panel(Text("loading…", style=DIM), title="CHART", box=box.HEAVY, border_style="grey35")
        quote = self.quotes[self.chart_index % len(self.quotes)]
        spark = quote.get("spark") or []
        up = (quote.get("change") or 0) >= 0
        color = "green3" if up else "red1"

        body = Text()
        body.append(f" {quote['symbol']} ", style="black on orange1")
        body.append(f"  {fmt(quote.get('last'))}  ", style="bold white")
        body.append_text(change_text(quote.get("change"), quote.get("change_pct")))
        body.append("\n")

        # header(3) + executions(14) + footer(3) = 20 rows; chart is half the rest
        chart_height = max(6, (self.console.height - 20) // 2 - 4)
        chart_width = max(25, int(self.console.width * 0.4) - 4)

        candles = None
        if self.chart_data and self.chart_data.get("symbol") == quote["symbol"]:
            candles = candle_chart(self.chart_data.get("points", []), chart_width, chart_height)

        if candles is not None:
            body.append_text(candles)
            title = "[bold orange1] CANDLES (5m) [/]"
        else:
            clean = [v for v in spark if v is not None]
            hi = max(clean) if clean else None
            lo = min(clean) if clean else None
            body.append(f" session high {fmt(hi)}  low {fmt(lo)}\n\n", style=DIM)
            for row in block_chart(spark, width=chart_width - 2, height=chart_height - 3):
                body.append(" " + row + "\n", style=color)
            title = "[bold orange1] INTRADAY (5m) [/]"
        return Panel(body, title=title, box=box.HEAVY, border_style="grey35")

    def news_panel(self) -> Panel:
        items = self.news.get("items", [])
        body = Text()
        if not items:
            body.append("no headlines yet…", style=DIM)
        for item in items:
            stamp = "--:--"
            if item.get("published_at"):
                try:
                    stamp = str(item["published_at"]).replace("T", " ")[11:16] or "--:--"
                except Exception:
                    pass
            body.append(f" {stamp} ", style="orange1")
            body.append(f"{(item.get('symbol') or ''):<5}", style="bold white")
            score = item.get("sentiment")
            if score is not None:
                senti_style = "green3" if score >= 0.25 else "red1" if score <= -0.25 else DIM
                body.append(f"{score:+.2f} ", style=senti_style)
            else:
                body.append("      ")
            body.append(f"{(item.get('source') or '')[:12]:<12} ", style=DIM)
            title = (item.get("title") or "").strip()
            # right column is 2/5 of the screen; leave room for the prefix
            limit = max(20, int(self.console.width * 0.4) - 38)
            body.append(title[:limit] + ("…" if len(title) > limit else "") + "\n")
        title = f"[bold orange1] NEWSWIRE [/][grey50]({self.news.get('source', '—')})[/]"
        return Panel(body, title=title, box=box.HEAVY, border_style="grey35")

    def positions_panel(self) -> Panel:
        table = Table(box=box.SIMPLE_HEAVY, expand=True, padding=(0, 1), header_style=AMBER)
        for col, justify in (
            ("TICKER", "left"), ("QTY", "right"), ("AVG", "right"),
            ("LAST", "right"), ("uP&L", "right"), ("rP&L", "right"),
        ):
            table.add_column(col, justify=cast(Any, justify), no_wrap=True)

        if not self.positions:
            table.add_row(Text("no open positions — start: quantbot trade SPY QQQ", style=DIM),
                          "", "", "", "", "")
        for row in self.positions[:8]:
            qty = float(row["quantity"])
            upnl = row.get("unrealized_pnl")
            rpnl = float(row.get("realized_pnl") or 0.0)
            table.add_row(
                Text(str(row["symbol"]), style="bold white"),
                Text(fmt(qty, "{:,.4f}"), style="green3" if qty >= 0 else "red1"),
                fmt(row.get("avg_price")),
                Text(fmt(row.get("last")), style="orange1"),
                Text(fmt(upnl, "{:+,.2f}"), style="green3" if (upnl or 0) >= 0 else "red1"),
                Text(fmt(rpnl, "{:+,.2f}"), style="green3" if rpnl >= 0 else "red1"),
            )

        title = "[bold orange1] POSITIONS [/]"
        if self.portfolio:
            dd = self.portfolio["drawdown"]
            title += (
                f"[grey50]cash {self.portfolio['cash']:,.0f} · eq {self.portfolio['equity']:,.0f}"
                f" · exp {self.portfolio['exposure'] * 100:.0f}% · dd {dd * 100:.1f}%[/]"
            )
        return Panel(table, title=title, box=box.HEAVY, border_style="grey35")

    def executions_panel(self) -> Panel:
        table = Table(box=box.SIMPLE_HEAVY, expand=True, padding=(0, 1), header_style=AMBER)
        for col, justify in (
            ("TIME", "left"), ("ID", "left"), ("TICKER", "left"), ("SIDE", "left"),
            ("QTY", "right"), ("TYPE", "left"), ("LIMIT", "right"),
            ("FILLED", "right"), ("STATUS", "left"),
        ):
            table.add_column(col, justify=cast(Any, justify), no_wrap=True)

        orders = self.executions.get("orders", [])
        if not orders:
            table.add_row(Text("no executions yet — run `quantbot trade SPY` to trade live", style=DIM),
                          "", "", "", "", "", "", "", "")
        for order in orders[:10]:
            side = (order.get("side") or "").upper()
            side_style = "bold green3" if side in ("LONG", "BUY") else "bold red1"
            status = (order.get("status") or "").upper()
            status_style = "green3" if status in ("FILLED", "QUEUED", "NEW", "ACCEPTED") else "yellow3"
            created = str(order.get("created_at") or "")[5:16].replace("T", " ")
            table.add_row(
                Text(created, style=DIM),
                str(order.get("id") or "—")[:6],
                Text(order.get("symbol") or "", style="bold white"),
                Text(side, style=side_style),
                fmt(order.get("quantity"), "{:,.2f}"),
                order.get("order_type") or "—",
                fmt(order.get("limit_price")),
                fmt(order.get("filled_avg_price")),
                Text(status, style=status_style),
            )
        title = f"[bold orange1] EXECUTIONS [/][grey50]({self.executions.get('source', '—')})[/]"
        return Panel(table, title=title, box=box.HEAVY, border_style="grey35")

    def footer(self) -> Panel:
        text = Text()
        text.append(" Ctrl+C ", style="black on orange1")
        text.append(" exit ", style=DIM)
        text.append(f"  refresh {self.interval}s · chart rotates through watchlist · "
                    f"news via {self.news.get('source', '—')} · executions via "
                    f"{self.executions.get('source', '—')} ", style=DIM)
        return Panel(text, box=box.HEAVY, style="grey35", padding=(0, 0))

    def render(self) -> Layout:
        layout = Layout()
        layout.split_column(
            Layout(self.header(), name="header", size=3),
            Layout(name="body", ratio=2),
            Layout(name="bottom", size=14),
            Layout(self.footer(), name="footer", size=3),
        )
        layout["bottom"].split_row(
            Layout(self.positions_panel(), name="positions", ratio=2),
            Layout(self.executions_panel(), name="executions", ratio=3),
        )
        layout["body"].split_row(
            Layout(self.watchlist(), name="watchlist", ratio=3),
            Layout(name="right", ratio=2),
        )
        layout["body"]["right"].split_column(
            Layout(self.chart(), name="chart", ratio=1),
            Layout(self.news_panel(), name="news", ratio=1),
        )
        return layout

    # ---------------------------------------------------------------- loop

    def run(self) -> None:
        self.console.print("[orange1]Connecting to market data…[/]")
        self.fetch()
        try:
            with Live(self.render(), console=self.console, screen=True, refresh_per_second=4) as live:
                while True:
                    for _ in range(self.interval):
                        time.sleep(1)
                        live.update(self.render())  # keep the clock ticking
                    self.fetch()
                    live.update(self.render())
        except KeyboardInterrupt:
            self.console.print("[orange1]QuantBot terminal closed.[/]")


def run_live_terminal(app: QuantBotApp, symbols: list[str], interval: int = 15) -> None:
    import sys

    # Legacy Windows consoles default to cp1252, which can't encode the
    # box/arrow/spark glyphs this UI is made of.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass
    BloombergTerminal(app, symbols, interval=interval).run()
