"""A compact tool-calling loop that preserves the complete interaction history."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from typing import Any

from openai import OpenAI

from .tools import TOOL_FUNCTIONS, TOOL_SCHEMAS, ToolInputError

logger = logging.getLogger("stock_research_agent")

SYSTEM_PROMPT = """You are a careful stock-news research assistant. Research the requested ticker using live tools.
This application makes exactly three LLM calls: first news lookup, second price lookup, then a final report. Between calls two and three, the application itself links article dates to prices with a third custom tool and supplies that result to you.
Do not imply that news caused a price move; only report date-based associations. Cite article links in Markdown. Be concise.
When requesting tools, you may include one short public progress sentence, but never reveal private hidden reasoning. On the third call, write the final report using every prior result. Your final answer must state source limitations and 'Not financial advice.'"""


def _event(kind: str, **data: Any) -> dict[str, Any]:
    return {"kind": kind, **data}


def _short_json(value: Any, limit: int = 4000) -> str:
    """Make terminal logs useful without accidentally printing an unlimited payload."""
    text = json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "... [truncated in terminal log]"


def _run_model_requested_tool(
    turn: int,
    expected_name: str,
    assistant_message: Any,
    messages: list[dict[str, Any]],
    trace: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Execute one forced model tool call and append its result to the conversation."""
    tool_calls = assistant_message.tool_calls or []
    if len(tool_calls) != 1 or tool_calls[0].function.name != expected_name:
        error = f"The model did not request the required tool '{expected_name}' for step {turn}."
        logger.warning("STEP %d | TOOL ERROR | %s", turn, error)
        trace.append(_event("tool_error", name=expected_name, message=error))
        return None

    call = tool_calls[0]
    try:
        arguments = json.loads(call.function.arguments)
        logger.info("STEP %d | TOOL CALL | %s | input=%s", turn, expected_name, _short_json(arguments))
        trace.append(_event("tool_call", name=expected_name, arguments=arguments))
        result = TOOL_FUNCTIONS[expected_name](**arguments)
        tool_content = json.dumps({"ok": True, "data": result}, default=str)
        logger.info("STEP %d | TOOL RESULT | %s | output=%s", turn, expected_name, _short_json(result))
        trace.append(_event("tool_result", name=expected_name, result=result))
        messages.append({"role": "tool", "tool_call_id": call.id, "content": tool_content})
        return result
    except (json.JSONDecodeError, TypeError, ToolInputError) as exc:
        tool_content = json.dumps({"ok": False, "error": str(exc)})
        logger.warning("STEP %d | TOOL ERROR | %s | %s", turn, expected_name, exc)
        trace.append(_event("tool_error", name=expected_name, message=str(exc)))
        messages.append({"role": "tool", "tool_call_id": call.id, "content": tool_content})
        return None


def _link_results_for_final_answer(
    news: dict[str, Any] | None,
    prices: dict[str, Any] | None,
    messages: list[dict[str, Any]],
    trace: list[dict[str, Any]],
) -> None:
    """Run custom tool three after model call two, then pass its output to call three."""
    if not news or not prices:
        error = "Could not link news to prices because an earlier live-data tool did not return usable data."
        logger.warning("BETWEEN STEPS 2 AND 3 | TOOL ERROR | %s", error)
        trace.append(_event("tool_error", name="link_news_to_price_moves", message=error))
        messages.append({"role": "user", "content": f"APPLICATION TOOL RESULT: {error} Write a cautious final report with the usable data."})
        return

    arguments = {"articles": news.get("articles", []), "prices": prices.get("prices", [])}
    try:
        logger.info("BETWEEN STEPS 2 AND 3 | TOOL CALL | link_news_to_price_moves | input=%s", _short_json(arguments))
        trace.append(_event("tool_call", name="link_news_to_price_moves", arguments=arguments, origin="application"))
        result = TOOL_FUNCTIONS["link_news_to_price_moves"](**arguments)
        logger.info("BETWEEN STEPS 2 AND 3 | TOOL RESULT | link_news_to_price_moves | output=%s", _short_json(result))
        trace.append(_event("tool_result", name="link_news_to_price_moves", result=result, origin="application"))
        # This tool is application-orchestrated, so it has no model tool-call ID.
        # Its full result is still appended to the history before LLM call three.
        messages.append({"role": "user", "content": "APPLICATION TOOL RESULT — link_news_to_price_moves:\n" + json.dumps(result, default=str)})
    except ToolInputError as exc:
        logger.warning("BETWEEN STEPS 2 AND 3 | TOOL ERROR | link_news_to_price_moves | %s", exc)
        trace.append(_event("tool_error", name="link_news_to_price_moves", message=str(exc)))
        messages.append({"role": "user", "content": f"APPLICATION TOOL ERROR — link_news_to_price_moves: {exc}. Write a cautious final report with the usable data."})


def run_stock_research(ticker: str) -> dict[str, Any]:
    """Run repeated model calls; each call receives every earlier message/tool result."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return {"answer": None, "trace": [_event("error", message="OPENROUTER_API_KEY is missing. Copy .env.example to .env and add an OpenRouter key.")]}

    ticker = ticker.strip().upper()
    if not ticker:
        return {"answer": None, "trace": [_event("error", message="Enter a stock ticker, for example MSFT or AAPL.")]}

    today = date.today()
    start = today - timedelta(days=5)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Research {ticker} from {start.isoformat()} through {today.isoformat()}. Link each relevant article date to the observed daily price movement."},
    ]
    trace = [_event("status", message=f"Starting live research for {ticker}: {start.isoformat()} to {today.isoformat()}.")]
    # OpenRouter uses an OpenAI-compatible Chat Completions endpoint. Its
    # openrouter/free route selects a currently available free tool-capable model.
    client = OpenAI(
        api_key=key,
        base_url="https://openrouter.ai/api/v1",
    )

    # Exactly three LLM calls (never more): news tool, price tool, final answer.
    # A third custom tool links the two live results between turns 2 and 3.
    collected_news: dict[str, Any] | None = None
    collected_prices: dict[str, Any] | None = None
    required_tools = {1: "search_company_news", 2: "get_daily_price_history"}
    for turn in range(1, 4):
        logger.info("STEP %d | LLM QUERY | sending complete history: %d messages", turn, len(messages))
        logger.info("STEP %d | LLM QUERY HISTORY | %s", turn, _short_json(messages))
        try:
            request: dict[str, Any] = {
                "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"),
                "messages": messages,
                "temperature": 0.2,
            }
            if turn in required_tools:
                expected_name = required_tools[turn]
                request["tools"] = TOOL_SCHEMAS
                request["tool_choice"] = {"type": "function", "function": {"name": expected_name}}
            response = client.chat.completions.create(**request)
        except Exception as exc:
            logger.exception("STEP %d | LLM ERROR", turn)
            trace.append(_event("error", message=f"The OpenRouter request failed: {exc}. Check OPENROUTER_API_KEY, OPENROUTER_MODEL, free-tier limits, and your connection."))
            return {"answer": None, "trace": trace}

        assistant_message = response.choices[0].message
        messages.append(assistant_message.model_dump(exclude_none=True))
        tool_calls = assistant_message.tool_calls or []
        logger.info(
            "STEP %d | LLM RESPONSE | %s",
            turn,
            assistant_message.content or f"Requested {len(tool_calls)} tool call(s): {', '.join(call.function.name for call in tool_calls)}",
        )
        trace.append(_event(
            "model_response",
            message=assistant_message.content or f"The model requested {len(tool_calls)} tool call(s).",
            history_messages=len(messages),
        ))
        if turn == 3:
            final = assistant_message.content or "The model finished without a written report."
            logger.info("STEP %d | FINAL RESULT | %s", turn, final)
            trace.append(_event("final", message=final))
            return {"answer": final, "trace": trace}

        expected_name = required_tools[turn]
        trace.append(_event("agent_update", message=f"Step {turn}: performing {expected_name} as required by the three-call workflow."))
        result = _run_model_requested_tool(turn, expected_name, assistant_message, messages, trace)
        if turn == 1:
            collected_news = result
        else:
            collected_prices = result
            _link_results_for_final_answer(collected_news, collected_prices, messages, trace)

    message = "The three-call research workflow ended unexpectedly before its final report. Try again."
    trace.append(_event("error", message=message))
    return {"answer": None, "trace": trace}
