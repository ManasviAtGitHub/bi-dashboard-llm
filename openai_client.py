"""Minimal OpenAI Responses API client (no external deps)."""
from __future__ import annotations

import json
import urllib.request
from typing import Any

from config import get_env

class OpenAIClient:
    def __init__(self, api_key: str | None = None, endpoint: str = "https://api.openai.com/v1/responses") -> None:
        self.api_key = api_key or get_env("OPENAI_API_KEY")
        if not self.api_key:
            raise RuntimeError("Missing OPENAI_API_KEY in environment")
        self.endpoint = endpoint

    def create_response(self, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.endpoint, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {self.api_key}")
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))


def extract_output_text(resp: dict[str, Any]) -> str:
    # Responses API returns output array with messages; aggregate output_text items.
    output = resp.get("output", [])
    texts: list[str] = []
    for item in output:
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                texts.append(content.get("text", ""))
    return "\n".join(t for t in texts if t).strip()
