# Monday.com BI Agent

A production-style BI agent that answers founder-level questions using **live monday.com data**, with visible tool traces and data-quality caveats. The agent routes intent with an LLM, fetches live board data, normalizes messy fields, and returns structured answers (summary + table + caveats).

## Features
- Live monday.com GraphQL calls on every query (no caching of business data).
- LLM router + analyst for flexible, non-hardcoded questions.
- Data normalization + quality reporting.
- Chat UI with tool traces, filter logs, tables, and CSV export.

## Project Structure
- `web/server.py` — HTTP server + agent logic
- `web/index.html` — Chat UI
- `config.py` — env loader + board IDs
- `monday_client.py` — monday.com GraphQL client
- `normalize.py` — cleaning helpers
- `openai_client.py` — OpenAI API client
- `Decision_Log.html` — decision log

## Requirements
- Python 3.10+
- monday.com API token
- OpenAI API key

## Environment Variables
Create `.env` in the project root:
```
MONDAY_API_TOKEN=your_monday_token
DEAL_BOARD_ID=your_deal_board_id
WORK_BOARD_ID=your_work_board_id
OPENAI_API_KEY=your_openai_key
OPENAI_MODEL=gpt-4.1-mini
```

Notes:
- `OPENAI_MODEL` is optional (defaults to `gpt-4.1-mini`).
- Board IDs are the numbers from the monday.com board URL.

## Install
This project uses only the Python standard library. No third-party packages are required.

## Run Locally
```bash
python web/server.py
```
Then open: `http://localhost:8000`

## How It Works (Short)
1. User asks a question in the UI.
2. LLM router selects a tool (analyze or clarify).
3. Agent fetches live data from monday.com.
4. Normalization + quality report is produced.
5. LLM analyst generates a structured response.
6. UI renders tables + caveats with CSV export.

## Notes
- The agent uses session-based memory tied to `session_id` in the UI.
- The analyst operates on a truncated row sample for safety/performance.

## Deployment
You can deploy `web/server.py` on Render/Railway/Fly.io with a Python runtime and the same environment variables.

## Decision Log
See `Decision_Log.html` for architecture, tradeoffs, and assumptions.
