# 07 — Operations Runbook

How to run QuantBot as a service: auth, monitoring, backup/restore, and the
knobs that matter. Everything here refers to shipped functionality.

## Deployment checklist

1. **Auth on** (any non-localhost deployment):
   ```bash
   QB_AUTH_ENABLED=1
   QB_AUTH_SECRET=$(openssl rand -hex 32)   # stable across restarts
   QB_ADMIN_PASSWORD=...                    # set only the roles you need
   QB_TRADER_PASSWORD=...                   # can run /api/run + /api/universe
   QB_VIEWER_PASSWORD=...                   # read-only dashboards
   QB_COOKIE_SECURE=1                       # behind HTTPS
   ```
   Roles: viewer < trader < admin. Sessions are HMAC-signed cookies
   (`QB_SESSION_TTL_HOURS`, default 12). Login is limited to 5 attempts/min/IP;
   heavy endpoints (run/universe/scanner/insights) to 30 req/min/IP.
2. **Logging**: `QB_LOG_JSON=1` for structured logs (one JSON object per
   line), `QB_LOG_LEVEL=INFO|DEBUG|WARNING`.
3. **Error monitoring**: `pip install "quantbot[monitoring]"` and set
   `QB_SENTRY_DSN`. Without the SDK or DSN this is a silent no-op.
4. **Database**: default SQLite runs in WAL mode (web + trader can share the
   file). Migrations run automatically at web startup
   (`repository.migrate()`); legacy pre-Alembic files are stamped and
   upgraded in place. For PostgreSQL set `DATABASE_URL` — same migrations
   apply.

## Monitoring endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `/healthz` | public | liveness: `{"status": "ok"}` |
| `/metrics` | public | Prometheus text: `quantbot_http_requests_total{method,path,status}`, `quantbot_http_request_duration_seconds_{count,sum}{path}`, `quantbot_cache_requests_total{status=hit\|miss}`, `quantbot_uptime_seconds` |

Every response also carries `X-Response-Time-Ms`; cached data endpoints add
`X-Cache: hit|miss`. Route labels use templates (`/api/intraday/{symbol}`),
so cardinality stays bounded.

Suggested alerts: 5xx rate > 1% (requests_total by status), p95 duration
> 2 s on `/api/quotes` (cache should make it ~ms — a spike means the vendor
path is being hit), cache hit ratio < 50% sustained.

## Backup & restore

**Backup** (online-safe against SQLite, WAL included):

```bash
quantbot backup                    # -> ./backups/quantbot-<UTC>.db (+ state file)
quantbot backup --dest /srv/backups --keep 30
# cron: 15 0 * * *  cd /srv/quantbot && quantbot backup --dest /srv/backups --keep 30
```

Each run snapshots `quantbot.db` via the SQLite online-backup API and copies
`quantbot_state.json` (portfolio cash/peak-equity fallback store) when
present, then prunes to the newest `--keep` of each. Ship the backup
directory to object storage with your tool of choice (rclone/aws s3 sync).

**Restore**:

1. Stop the web server and trader.
2. `cp backups/quantbot-<stamp>.db quantbot.db` (and the matching
   `quantbot_state-<stamp>.json` → `quantbot_state.json` if used).
3. Start the server — `migrate()` brings an older snapshot to the current
   schema automatically.

Source-of-truth notes: the **positions table** carries realized PnL — it is
the record that matters. Signals/orders/bars are re-derivable research data.
Redis (when configured) holds only rebuildable hot state.

**PostgreSQL**: `quantbot backup` intentionally refuses; schedule
`pg_dump -Fc "$DATABASE_URL" > quantbot-$(date -u +%Y%m%dT%H%M%SZ).dump`
and test `pg_restore` quarterly.

## Cache tuning

`QB_QUOTES_CACHE_TTL` (8 s), `QB_BARS_CACHE_TTL` (30 s), `QB_NEWS_CACHE_TTL`
(120 s), `QB_HISTORY_CACHE_TTL` (900 s). Raise TTLs if the host is getting
rate-limited by yfinance; the dashboard's own polling intervals already sit
above these defaults. The cache is per-process — run one web process, or
accept per-process caches until the Redis backend lands (docs/03 §2).

## Known operational limits

- One web process per SQLite file is the tested configuration (WAL makes the
  web + trader pair safe; horizontal web scaling needs PostgreSQL).
- Auth secret unset ⇒ ephemeral secret is generated and **sessions reset on
  restart** (a warning is logged).
- `/metrics` and `/healthz` are intentionally public; keep them firewalled if
  that matters in your deployment.
