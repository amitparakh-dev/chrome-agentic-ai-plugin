"""Live-data tools exposed to the LLM through OpenAI function calling."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import yfinance as yf
from xml.etree import ElementTree


class ToolInputError(ValueError):
    """An error that is safe and helpful to show in the extension trace."""


def _as_iso_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ToolInputError(f"'{field}' must be YYYY-MM-DD; received {value!r}.") from exc


def _clean_ticker(ticker: str) -> str:
    clean = (ticker or "").strip().upper()
    if not clean or len(clean) > 12 or not all(c.isalnum() or c in ".-" for c in clean):
        raise ToolInputError("'ticker' must be a short market symbol such as MSFT, AAPL, or BRK-B.")
    return clean


def search_company_news(ticker: str, start_date: str, end_date: str) -> dict[str, Any]:
    """Find dated company news, using NewsAPI when configured and RSS otherwise."""
    symbol = _clean_ticker(ticker)
    start, end = _as_iso_date(start_date, "start_date"), _as_iso_date(end_date, "end_date")
    if start > end:
        raise ToolInputError("'start_date' must be on or before 'end_date'.")

    api_key = os.getenv("NEWS_API_KEY")
    if api_key:
        try:
            response = httpx.get(
                "https://newsapi.org/v2/everything",
                params={"q": symbol, "from": start.isoformat(), "to": end.isoformat(), "sortBy": "publishedAt", "pageSize": 15, "apiKey": api_key},
                timeout=15,
            )
            response.raise_for_status()
            articles = response.json().get("articles", [])
            return {
                "source": "NewsAPI",
                "articles": [
                    {"date": (a.get("publishedAt") or "")[:10], "title": a.get("title"), "url": a.get("url"), "publisher": (a.get("source") or {}).get("name")}
                    for a in articles if a.get("url")
                ],
            }
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolInputError(f"NewsAPI could not return articles: {exc}. Check NEWS_API_KEY or try again later.") from exc

    # Public fallback: no API key required. RSS may return fewer/less precise results.
    query = f"{symbol} stock when:{max(1, (end - start).days)}d"
    try:
        response = httpx.get("https://news.google.com/rss/search", params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}, timeout=15)
        response.raise_for_status()
        root = ElementTree.fromstring(response.text)
        articles = []
        for item in root.findall("./channel/item")[:15]:
            pub = item.findtext("pubDate", "")
            parsed = datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %Z").date() if pub else None
            if parsed and start <= parsed <= end:
                articles.append({"date": parsed.isoformat(), "title": item.findtext("title"), "url": item.findtext("link"), "publisher": item.findtext("source") or "Google News"})
        return {"source": "Google News RSS fallback", "articles": articles, "note": "Set NEWS_API_KEY for more complete results."}
    except (httpx.HTTPError, ElementTree.ParseError, ValueError) as exc:
        raise ToolInputError(f"News search failed: {exc}. Check your internet connection and try again.") from exc


def get_daily_price_history(ticker: str, start_date: str, end_date: str) -> dict[str, Any]:
    """Get daily close and daily percentage move for a listed market symbol."""
    symbol = _clean_ticker(ticker)
    start, end = _as_iso_date(start_date, "start_date"), _as_iso_date(end_date, "end_date")
    if start > end:
        raise ToolInputError("'start_date' must be on or before 'end_date'.")
    try:
        # yfinance end is exclusive; add a day so end_date is included.
        frame = yf.download(symbol, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(), auto_adjust=True, progress=False)
        if frame.empty:
            raise ToolInputError(f"No price data was found for {symbol}. Confirm the symbol and dates.")
        close = frame["Close"]
        if hasattr(close, "columns"):
            close = close.iloc[:, 0]
        output = []
        previous = None
        for index, value in close.items():
            value = float(value)
            move = None if previous is None else round((value / previous - 1) * 100, 2)
            output.append({"date": index.date().isoformat(), "close": round(value, 2), "change_pct": move})
            previous = value
        return {"ticker": symbol, "currency": "as reported by Yahoo Finance", "prices": output}
    except ToolInputError:
        raise
    except Exception as exc:
        raise ToolInputError(f"Price lookup failed for {symbol}: {exc}. The market data source may be unavailable; try again later.") from exc


def link_news_to_price_moves(articles: list[dict[str, Any]], prices: list[dict[str, Any]]) -> dict[str, Any]:
    """Link each article to its publishing trading day (or next available trading day)."""
    if not isinstance(articles, list) or not isinstance(prices, list):
        raise ToolInputError("'articles' and 'prices' must both be arrays returned by the earlier tools.")
    price_by_date = {entry.get("date"): entry for entry in prices if entry.get("date")}
    available_dates = sorted(price_by_date)
    if not available_dates:
        raise ToolInputError("No usable prices were provided. Call get_daily_price_history first.")
    links = []
    for article in articles[:15]:
        published = article.get("date")
        if not published:
            continue
        market_date = next((d for d in available_dates if d >= published), None)
        if not market_date:
            continue
        quote = price_by_date[market_date]
        links.append({
            "article_date": published,
            "market_date": market_date,
            "title": article.get("title"),
            "url": article.get("url"),
            "publisher": article.get("publisher"),
            "close": quote.get("close"),
            "change_pct": quote.get("change_pct"),
            "timing_note": "same trading day" if market_date == published else "next available trading day (article may have been published after hours or on a non-trading day)",
        })
    return {"linked_events": links, "caution": "This is a date-based association, not evidence that an article caused the price movement."}


TOOL_FUNCTIONS = {
    "search_company_news": search_company_news,
    "get_daily_price_history": get_daily_price_history,
    "link_news_to_price_moves": link_news_to_price_moves,
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_company_news",
            "description": "Find dated news articles about a stock in a date range. Use before relating news to price movement.",
            "parameters": {"type": "object", "properties": {"ticker": {"type": "string", "description": "Ticker, e.g. MSFT"}, "start_date": {"type": "string", "description": "YYYY-MM-DD"}, "end_date": {"type": "string", "description": "YYYY-MM-DD"}}, "required": ["ticker", "start_date", "end_date"], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_daily_price_history",
            "description": "Get live daily closing prices and percentage moves for a ticker and date range.",
            "parameters": {"type": "object", "properties": {"ticker": {"type": "string", "description": "Ticker, e.g. MSFT"}, "start_date": {"type": "string", "description": "YYYY-MM-DD"}, "end_date": {"type": "string", "description": "YYYY-MM-DD"}}, "required": ["ticker", "start_date", "end_date"], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "link_news_to_price_moves",
            "description": "Join articles to same-day or next-trading-day price movements. Call after the news and price tools.",
            "parameters": {"type": "object", "properties": {"articles": {"type": "array", "description": "Article array from search_company_news"}, "prices": {"type": "array", "description": "Price array from get_daily_price_history"}}, "required": ["articles", "prices"], "additionalProperties": False},
        },
    },
]
