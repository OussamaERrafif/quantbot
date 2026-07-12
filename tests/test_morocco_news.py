"""French financial sentiment + Moroccan press RSS provider (roadmap 3.6)."""

from __future__ import annotations

from quantbot.data.providers import MoroccanNewsProvider, _moroccan_aliases, _normalize_french
from quantbot.sentiment import is_french, label, score_text
from quantbot.settings import Settings

RSS_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Boursenews</title>
    <item>
      <title>Attijariwafa Bank : le bénéfice net bondit de 12% au premier semestre</title>
      <link>https://example.ma/atw-resultats</link>
      <pubDate>Fri, 10 Jul 2026 09:30:00 +0100</pubDate>
    </item>
    <item>
      <title>Managem chute après un avertissement sur les résultats</title>
      <link>https://example.ma/mng-warning</link>
      <pubDate>Sat, 11 Jul 2026 10:00:00 +0100</pubDate>
    </item>
    <item>
      <title>Le MASI recule de 0,4% dans un volume faible</title>
      <link>https://example.ma/masi</link>
      <pubDate>Sat, 11 Jul 2026 16:00:00 +0100</pubDate>
    </item>
    <item>
      <title>La bourse de Casablanca attend les indicateurs de Bank Al-Maghrib</title>
      <link>https://example.ma/bam</link>
      <pubDate>Thu, 09 Jul 2026 08:00:00 +0100</pubDate>
    </item>
    <item>
      <title></title>
    </item>
  </channel>
</rss>
"""


# ------------------------------------------------------------------ sentiment


def test_french_detection() -> None:
    assert is_french("Le bénéfice net de la banque progresse au premier semestre")
    assert not is_french("Company beats estimates, shares surge to record")
    assert not is_french("")


def test_french_headlines_score_bullish_and_bearish() -> None:
    bullish = score_text("Attijariwafa Bank : le bénéfice net bondit de 12% au premier semestre")
    bearish = score_text("Managem chute après un avertissement sur les résultats")
    neutral = score_text("La séance de la bourse de Casablanca en quelques chiffres")

    assert bullish > 0.25 and label(bullish) == "bullish"
    assert bearish < -0.25 and label(bearish) == "bearish"
    assert neutral == 0.0

    # elision: "s'envole" must hit the "envole" lexicon entry
    assert score_text("L'action Cosumar s'envole après la publication des résultats") > 0.25


def test_english_headlines_still_use_english_path() -> None:
    assert score_text("Stock plunges after SEC fraud probe and layoffs") < -0.25


# ------------------------------------------------------------------- provider


def test_moroccan_alias_catalog() -> None:
    aliases = _moroccan_aliases()
    assert aliases["attijariwafa"] == "ATW"
    assert aliases["managem"] == "MNG"
    assert aliases["masi"] == "MASI"
    assert "maroc" not in aliases  # generic words never tag alone
    assert _normalize_french("Société Métallurgique") == "societe metallurgique"


def _provider(feeds: str = "https://example.ma/rss") -> MoroccanNewsProvider:
    settings = Settings(QB_MOROCCO_NEWS_FEEDS=feeds)
    return MoroccanNewsProvider(settings, fetcher=lambda url: RSS_FIXTURE.encode("utf-8"))


def test_moroccan_news_parses_tags_and_sorts() -> None:
    items = _provider().news(["ATW", "MNG", "MASI"], limit=10)

    by_symbol = {i["symbol"]: i for i in items}
    assert by_symbol["ATW"]["url"] == "https://example.ma/atw-resultats"
    assert by_symbol["ATW"]["source"] == "Boursenews"
    assert by_symbol["ATW"]["published_at"].startswith("2026-07-10")
    assert "MNG" in by_symbol and "MASI" in by_symbol

    # tagged items come before general (symbol=None) market news
    symbols = [i["symbol"] for i in items]
    assert None in symbols and symbols.index(None) > symbols.index("ATW")
    # tagged block itself is newest-first
    assert symbols.index("MNG") < symbols.index("ATW")


def test_moroccan_news_filters_to_requested_symbols() -> None:
    items = _provider().news(["MNG"], limit=10)
    tagged = [i["symbol"] for i in items if i["symbol"]]
    assert tagged == ["MNG"]


def test_moroccan_news_survives_a_broken_feed() -> None:
    def flaky(url: str) -> bytes:
        if "bad" in url:
            raise RuntimeError("boom")
        return RSS_FIXTURE.encode("utf-8")

    settings = Settings(QB_MOROCCO_NEWS_FEEDS="https://bad.ma/rss,https://good.ma/rss")
    provider = MoroccanNewsProvider(settings, fetcher=flaky)
    items = provider.news(["ATW"], limit=5)
    assert any(i["symbol"] == "ATW" for i in items)
