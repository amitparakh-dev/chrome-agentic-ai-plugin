# Stock Research Agent

> A transparent, agentic Chrome extension that connects recent company news with live daily stock-price movements.

Stock Research Agent is a small, Python-based demonstration of an LLM agent that performs work an LLM cannot reliably do alone: it retrieves current market data, retrieves dated news, links the two datasets, and produces a sourced research brief. The extension makes its workflow observable by displaying every model turn, tool call, tool result, and error.

> **Educational use only.** This project does not provide investment advice. A date-based association between an article and a market move is not evidence of causation.

## Highlights

- **Three-call agent workflow** — exactly three LLM requests, with no possible fourth model call.
- **Complete context continuity** — each LLM request receives all preceding model responses and tool outputs.
- **Live external data** — company news, daily market prices, and deterministic news-to-price linking.
- **Transparent action trace** — Chrome popup and server logs expose model actions, tool inputs, outputs, and errors.
- **Secure local key handling** — API keys live only in `.env`; they are never stored in the extension.
- **Free-model testing** — uses OpenRouter’s `openrouter/free` route by default.

## Architecture

```text
Chrome Extension Popup
        │  localhost request
        ▼
FastAPI Python Server
        │
        ├── OpenRouter LLM (three calls only)
        ├── NewsAPI or Google News RSS
        └── Yahoo Finance via yfinance
        │
        ▼
Visible action trace + final research brief
```

## Agent workflow

The workflow is intentionally deterministic for easy demonstration and evaluation:

```text
LLM Call 1
  └── search_company_news
        └── tool result appended to conversation history

LLM Call 2 (receives all prior interaction)
  └── get_daily_price_history
        └── tool result appended to conversation history

Application tool (between calls 2 and 3)
  └── link_news_to_price_moves
        └── linking result appended to conversation history

LLM Call 3 (receives complete history)
  └── final, sourced research brief
```

The application displays a public action/reasoning trace rather than private hidden model reasoning.

## Custom tools

| Tool | Description | Example error handling |
| --- | --- | --- |
| `search_company_news` | Retrieves dated company articles for a selected range. | Explains failed news requests and suggests checking the key or connection. |
| `get_daily_price_history` | Retrieves daily closes and daily percentage movements. | Explains when no price data is available or the ticker is invalid. |
| `link_news_to_price_moves` | Associates an article with the same or next available trading day. | Explains when supplied article or price data is unusable. |

All tool definitions include a clear name, description, JSON schema, required parameters, and helpful validation messages in `server/tools.py`.

## Prerequisites

- Python 3.10 or later
- Google Chrome
- An [OpenRouter API key](https://openrouter.ai/keys)

## Installation

Clone the repository and open its directory:

```powershell
git clone <your-repository-url>
cd chrome-agentic-ai-plugin
```

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies and create local configuration:

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and add your key:

```env
OPENROUTER_API_KEY=sk-or-v1-your-key-here
OPENROUTER_MODEL=openrouter/free
NEWS_API_KEY=
```

`NEWS_API_KEY` is optional. When it is blank, the project uses Google News RSS as a fallback.

## Run the server

From the project directory, with the virtual environment active:

```powershell
uvicorn server.main:app --reload --port 8000
```

The server runs locally at `http://127.0.0.1:8000`. Keep this terminal open while using the extension. It prints an auditable activity log such as:

```text
STEP 1 | LLM QUERY | sending complete history: 2 messages
STEP 1 | LLM RESPONSE | Requested 1 tool call(s): search_company_news
STEP 1 | TOOL CALL | search_company_news | input=...
STEP 1 | TOOL RESULT | search_company_news | output=...
...
STEP 3 | FINAL RESULT | ...
```

## Load the Chrome extension

1. Open `chrome://extensions` in Google Chrome.
2. Enable **Developer mode**.
3. Select **Load unpacked**.
4. Choose the repository’s `extension` directory.
5. Open the extension, enter a ticker, and select **Research**.

Examples:

| Market | Ticker format | Example |
| --- | --- | --- |
| United States | Symbol | `NVDA`, `MSFT`, `AAPL` |
| India — NSE | Symbol + `.NS` | `INFY.NS`, `LICI.NS`, `ITC.NS`, `YESBANK.NS` |

## Validation

Run the included static validation script before a demonstration:

```powershell
python verify_project.py
```

It confirms that the project enforces the three-call limit, retains growing conversation history, includes three custom tools and schemas, logs every step, and renders the action trace.

## Project structure

```text
.
├── extension/              # Chrome Manifest V3 popup
│   ├── manifest.json
│   ├── popup.html
│   ├── popup.css
│   └── popup.js
├── server/                 # FastAPI agent backend
│   ├── agent.py            # Three-call orchestration and logging
│   ├── tools.py            # Live-data tools and schemas
│   └── main.py             # API and local CORS configuration
├── .env.example            # Safe configuration template
├── requirements.txt
└── verify_project.py       # Assignment requirement checks
```

## Security and privacy

- Never commit `.env` or share an API key.
- The Chrome extension contains no API key and talks only to the local server.
- Use a dedicated OpenRouter key with a low spending limit for demos.
- Do not submit personal, confidential, or financial-account information to a free model provider.
- If a key is exposed, revoke it and create a replacement immediately.

## Known limitations

- Yahoo Finance, RSS feeds, and free-model providers can be delayed, rate-limited, or temporarily unavailable.
- News availability and relevance can vary by company and exchange.
- The system links events by date; it does not claim that an article caused a price movement.
- Free OpenRouter usage is subject to provider availability and rate limits.

## License

This project is provided for educational and demonstration purposes. Add your preferred license before publishing or distributing it.
