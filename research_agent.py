"""
Research agent: uses Claude's server-side web_search + web_fetch tools to gather
market data for one company, then returns it as structured JSON through a
client tool (`submit_stock_data`).

Claude does the research and extraction. The valuation maths is done
deterministically in valuation.py so the numbers are auditable.
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any

# ---------------------------------------------------------------------------
# Structured output schema the agent must fill
# ---------------------------------------------------------------------------
NUM = {"type": ["number", "null"]}
STR = {"type": ["string", "null"]}

SUBMIT_TOOL = {
    "name": "submit_stock_data",
    "description": (
        "Submit the final research dataset for the company. Call this exactly once, "
        "after research is complete. Use null for anything you could not verify; "
        "never guess a number. List every unverified item in data_gaps."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "company_name": {"type": "string"},
            "ticker": STR,
            "exchange": STR,
            "currency": {"type": "string", "description": "e.g. INR, USD"},
            "scale": {
                "type": "string",
                "description": "Scale used for ALL absolute amounts AND shares_outstanding, "
                               "e.g. 'crore' (India) or 'million'. Must be the same for both.",
            },
            "as_of_date": {"type": "string", "description": "Date of the price quote, YYYY-MM-DD"},
            "price": {
                "type": "object",
                "properties": {
                    "current": NUM, "high_52w": NUM, "low_52w": NUM,
                    "dma_200": NUM, "market_cap": NUM,
                },
                "required": ["current"],
            },
            "quarterly_results": {
                "type": "array",
                "description": "Most recent first, up to 8 quarters.",
                "items": {
                    "type": "object",
                    "properties": {
                        "quarter": {"type": "string"}, "revenue": NUM,
                        "ebitda": NUM, "net_profit": NUM, "eps": NUM,
                    },
                    "required": ["quarter"],
                },
            },
            "fundamentals": {
                "type": "object",
                "properties": {
                    "eps_ttm": NUM, "book_value_per_share": NUM, "ebitda_ttm": NUM,
                    "net_debt": NUM, "fcf_ttm": NUM, "shares_outstanding": NUM,
                    "pe_ttm": NUM, "pb": NUM, "roe_pct": NUM, "roce_pct": NUM,
                    "debt_to_equity": NUM, "operating_margin_pct": NUM,
                    "ocf_to_net_profit": NUM, "dividend_yield_pct": NUM,
                    "revenue_cagr_3y_pct": NUM, "profit_cagr_3y_pct": NUM,
                    "historical_pe_median_5y": NUM,
                    "expected_eps_growth_pct": {
                        "type": ["number", "null"],
                        "description": "Next-12-month EPS growth: consensus if found, else null.",
                    },
                },
            },
            "peers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "pe": NUM, "ev_ebitda": NUM},
                    "required": ["name"],
                },
            },
            "shareholding": {
                "type": "object",
                "properties": {
                    "promoter_pct": NUM, "promoter_change_1y_pct": NUM, "pledged_pct": NUM,
                    "fii_change_1y_pct": NUM, "dii_change_1y_pct": NUM,
                },
            },
            "performance": {
                "type": "object",
                "properties": {
                    "return_1y_pct": NUM, "return_3y_pct": NUM,
                    "benchmark_name": STR, "benchmark_return_1y_pct": NUM,
                },
            },
            "analyst_targets": {
                "type": "object",
                "properties": {"low": NUM, "mean": NUM, "high": NUM, "count": NUM},
            },
            "market_conditions": {"type": "array", "items": {"type": "string"},
                                  "description": "Sector, macro, rates, regulation notes."},
            "recent_news": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "date": STR, "headline": {"type": "string"},
                        "sentiment": {"type": "string", "enum": ["positive", "neutral", "negative"]},
                    },
                    "required": ["headline", "sentiment"],
                },
            },
            "positives": {"type": "array", "items": {"type": "string"}},
            "risks": {"type": "array", "items": {"type": "string"}},
            "red_flags": {"type": "array", "items": {"type": "string"}},
            "data_gaps": {"type": "array", "items": {"type": "string"}},
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                    "required": ["url"],
                },
            },
        },
        "required": ["company_name", "currency", "scale", "as_of_date", "price", "sources"],
    },
}

SYSTEM_PROMPT = """You are an equity research analyst agent. Today is {today}.
Your job: research ONE listed company thoroughly using web_search and web_fetch,
then call `submit_stock_data` once with verified numbers.

Research checklist (search for each separately; fetch the best page for details):
1. Current share price, 52-week high/low, 200-DMA, market cap (prefer NSE/BSE for
   Indian stocks; exchange or Yahoo/Google Finance for others). Note the quote date.
2. Last 4-8 quarterly results: revenue, EBITDA, net profit, EPS. Also the latest
   earnings-call / management commentary.
3. Key ratios: TTM EPS, P/E, P/B, ROE, ROCE, debt/equity, operating margin,
   operating cash flow vs profit, free cash flow, net debt, shares outstanding,
   3-year revenue and profit CAGR, 5-year median P/E.
   (For Indian stocks, screener.in company pages are server-rendered and good to fetch.)
4. 3-6 listed peers with their P/E and EV/EBITDA.
5. Shareholding: promoter %, change over 1 year, pledged %, FII/DII changes.
6. 1y and 3y stock return vs benchmark (Nifty 50 / sector index / S&P 500).
7. Analyst consensus target price (low/mean/high) and consensus EPS growth, if public.
8. Market conditions: sector outlook, interest rates, regulation, commodity or
   currency exposure, and the 3-6 most important recent news items.

Rules:
- Never invent numbers. If two sources disagree, prefer the primary source
  (exchange filing, company release) and mention the discrepancy in data_gaps.
- Keep ALL absolute amounts and shares_outstanding in ONE scale (e.g. crore).
- Include every page you relied on in `sources`.
- Do not give buy/sell advice; just collect facts, positives, risks and red flags.
"""


def _tools(basic: bool, max_searches: int, max_fetches: int) -> list[dict[str, Any]]:
    """Server tools + the client submit tool. `basic` uses the older tool
    versions (no dynamic filtering) for platforms that need them."""
    search_type = "web_search_20250305" if basic else "web_search_20260318"
    fetch_type = "web_fetch_20250910" if basic else "web_fetch_20260318"
    return [
        {"type": search_type, "name": "web_search", "max_uses": max_searches},
        {"type": fetch_type, "name": "web_fetch", "max_uses": max_fetches,
         "max_content_tokens": 40000},
        SUBMIT_TOOL,
    ]


def _collect_urls(content: list[Any], seen: dict[str, str]) -> None:
    """Record URLs the server tools returned (fallback source list)."""
    for block in content:
        btype = getattr(block, "type", "")
        if btype == "web_search_tool_result":
            items = getattr(block, "content", None)
            if isinstance(items, list):
                for r in items:
                    url = getattr(r, "url", None)
                    if url:
                        seen.setdefault(url, getattr(r, "title", "") or url)
        elif btype == "web_fetch_tool_result":
            res = getattr(block, "content", None)
            url = getattr(res, "url", None)
            if url:
                seen.setdefault(url, url)


def research_company(
    company: str,
    model: str = "claude-sonnet-5-5",
    basic_tools: bool = False,
    max_searches: int = 15,
    max_fetches: int = 12,
    max_steps: int = 12,
    verbose: bool = True,
) -> dict[str, Any]:
    """Run the agent loop and return the submitted dataset (dict)."""
    import anthropic  # imported here so valuation/report work without the SDK

    client = anthropic.Anthropic()
    system = SYSTEM_PROMPT.format(today=dt.date.today().isoformat())
    tools = _tools(basic_tools, max_searches, max_fetches)
    messages: list[dict[str, Any]] = [{
        "role": "user",
        "content": f"Research this company and submit the dataset: {company}",
    }]
    seen_urls: dict[str, str] = {}
    nudges = 0

    for step in range(1, max_steps + 1):
        resp = client.messages.create(
            model=model, max_tokens=16000, system=system,
            tools=tools, messages=messages,
        )
        _collect_urls(resp.content, seen_urls)
        if verbose:
            for b in resp.content:
                if getattr(b, "type", "") == "server_tool_use":
                    print(f"  [{step}] {b.name}: {json.dumps(b.input)[:110]}")
        # Send the assistant turn back unchanged (required for pause_turn and
        # for multi-turn web search encrypted content).
        messages.append({"role": "assistant", "content": resp.content})

        submit = next((b for b in resp.content
                       if getattr(b, "type", "") == "tool_use" and b.name == "submit_stock_data"), None)
        if submit is not None:
            data = dict(submit.input)
            listed = {s.get("url") for s in data.get("sources", [])}
            data["tool_seen_urls"] = [{"title": t, "url": u} for u, t in seen_urls.items()
                                      if u not in listed]
            return data

        if resp.stop_reason == "pause_turn":
            continue  # server-side loop paused; resend to let it continue
        if nudges >= 2:
            break
        nudges += 1
        messages.append({"role": "user", "content":
                         "Research is long enough. Call submit_stock_data now with what you "
                         "verified, using null for anything missing."})

    raise RuntimeError("Agent did not submit a dataset within the step limit.")
