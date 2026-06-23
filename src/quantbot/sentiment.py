"""Headline sentiment analysis for financial news.

Primary scorer is VADER (vaderSentiment, MIT) extended with a finance-specific
lexicon (VADER alone misses words like "downgrade" or "beats"). If VADER is not
installed, a small built-in lexicon keeps everything working.

Scores are in [-1, 1]: negative = bearish, positive = bullish.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

logger = logging.getLogger("quantbot.sentiment")

# Finance-specific terms layered on top of VADER's general lexicon.
# Values follow VADER's convention (-4 .. +4).
FINANCIAL_LEXICON: dict[str, float] = {
    # bullish
    "beat": 2.2, "beats": 2.2, "upgrade": 2.5, "upgraded": 2.5, "upgrades": 2.5,
    "outperform": 2.4, "outperforms": 2.4, "overweight": 1.8, "buy": 1.6,
    "bullish": 2.6, "rally": 2.3, "rallies": 2.3, "surge": 2.5, "surges": 2.5,
    "soar": 2.6, "soars": 2.6, "jump": 1.8, "jumps": 1.8, "gain": 1.6, "gains": 1.6,
    "record": 1.5, "breakout": 1.9, "dividend": 0.8, "buyback": 1.6, "profit": 1.6,
    "profits": 1.6, "growth": 1.4, "expands": 1.2, "raises": 1.5, "raised": 1.5,
    "tops": 1.9, "strong": 1.4, "momentum": 0.9, "boom": 2.0, "booms": 2.0,
    # bearish
    "miss": -2.2, "misses": -2.2, "missed": -2.2, "downgrade": -2.5, "downgraded": -2.5,
    "downgrades": -2.5, "underperform": -2.4, "underweight": -1.8, "sell": -1.4,
    "selloff": -2.5, "sell-off": -2.5, "bearish": -2.6, "plunge": -2.7, "plunges": -2.7,
    "tumble": -2.4, "tumbles": -2.4, "sink": -2.2, "sinks": -2.2, "slump": -2.3,
    "slumps": -2.3, "crash": -3.0, "crashes": -3.0, "drop": -1.6, "drops": -1.6,
    "fall": -1.5, "falls": -1.5, "slide": -1.7, "slides": -1.7, "warns": -2.0,
    "warning": -2.0, "lawsuit": -1.8, "probe": -1.6, "investigation": -1.6,
    "recall": -1.8, "bankruptcy": -3.2, "default": -2.5, "layoffs": -2.2,
    "cuts": -1.5, "cut": -1.3, "weak": -1.5, "losses": -1.8, "loss": -1.6,
    "inflation": -0.8, "recession": -2.4, "shortfall": -2.0, "halts": -1.7,
    "guidance cut": -2.5, "sec charges": -2.6, "fraud": -3.0, "nightmare": -2.4,
}

_TOKEN_RE = re.compile(r"[a-z][a-z\-']+")


@lru_cache(maxsize=1)
def _vader_analyzer() -> Any | None:
    try:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    except ImportError:
        logger.info("vaderSentiment not installed; using built-in financial lexicon only")
        return None

    analyzer = SentimentIntensityAnalyzer()
    analyzer.lexicon.update(FINANCIAL_LEXICON)
    return analyzer


def score_text(text: str) -> float:
    """Sentiment of one headline in [-1, 1]."""
    if not text or not text.strip():
        return 0.0

    analyzer = _vader_analyzer()
    if analyzer is not None:
        return float(analyzer.polarity_scores(text)["compound"])

    # Fallback: average the financial lexicon hits, squashed to [-1, 1]
    tokens = _TOKEN_RE.findall(text.lower())
    hits = [FINANCIAL_LEXICON[token] for token in tokens if token in FINANCIAL_LEXICON]
    if not hits:
        return 0.0
    return max(-1.0, min(1.0, sum(hits) / (len(hits) * 4.0)))


def label(score: float) -> str:
    if score >= 0.25:
        return "bullish"
    if score <= -0.25:
        return "bearish"
    return "neutral"


def annotate_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill in 'sentiment' (and 'sentiment_label') for news items lacking a score."""
    for item in items:
        if item.get("sentiment") is None:
            item["sentiment"] = round(score_text(item.get("title") or ""), 4)
        item["sentiment_label"] = label(float(item["sentiment"]))
    return items


def aggregate_by_symbol(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Average sentiment per symbol across a batch of scored news items."""
    buckets: dict[str, list[float]] = {}
    for item in items:
        symbol = item.get("symbol")
        score = item.get("sentiment")
        if symbol and score is not None:
            buckets.setdefault(str(symbol), []).append(float(score))

    return {
        symbol: {
            "score": round(sum(scores) / len(scores), 4),
            "label": label(sum(scores) / len(scores)),
            "articles": len(scores),
        }
        for symbol, scores in buckets.items()
    }


def sentiment_tilt(score: float | None, max_tilt: float = 0.2) -> float:
    """Confidence multiplier from sentiment: 1±max_tilt. None or neutral -> 1.0.

    Deliberately a small tilt, never a standalone trade trigger.
    """
    if score is None:
        return 1.0
    clamped = max(-1.0, min(1.0, float(score)))
    return 1.0 + max_tilt * clamped
