# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `main` branch | Yes |
| Older tags | No — please upgrade |

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report security issues privately:

1. Email **oussamaerra2002@gmail.com** with subject `[QuantBot Security]`
2. Include:
   - A clear description of the vulnerability
   - Steps to reproduce
   - Potential impact
   - Any suggested fix (optional)

You will receive an acknowledgement within **48 hours** and a resolution timeline within **7 days**.

## Secrets and API Keys

QuantBot reads secrets from environment variables (`.env` file). **Never commit `.env` to version control.** The `.gitignore` already excludes it.

If you accidentally commit credentials:

1. Rotate the affected keys immediately (Alpaca, Marketaux, X Bearer Token, etc.)
2. Use `git filter-repo` or BFG Repo Cleaner to purge the commit history
3. Force-push the cleaned history

## Dependency Security

Dependencies are pinned in `requirements.txt`. To audit:

```bash
pip install pip-audit
pip-audit -r requirements.txt
```

Run this regularly and update pinned versions when advisories are published.

## Live Trading Risk

Beyond software security, live trading carries **financial risk**:

- Start with paper trading (`ALPACA_BASE_URL=https://paper-api.alpaca.markets`)
- Set conservative risk limits (`DAILY_LOSS_LIMIT`, `MAX_DRAWDOWN_LIMIT`) in `.env`
- Never deploy with more capital than you can afford to lose
