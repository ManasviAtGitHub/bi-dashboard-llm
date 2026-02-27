"""Basic config loader for the Monday.com demo."""
from __future__ import annotations

from pathlib import Path
import os


def _load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    data: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        data[key] = val
    return data


_ENV_CACHE: dict[str, str] | None = None


def get_env(key: str, default: str | None = None) -> str | None:
    global _ENV_CACHE
    if _ENV_CACHE is None:
        env_path = Path(".env")
        _ENV_CACHE = _load_env_file(env_path)
    return os.environ.get(key) or _ENV_CACHE.get(key) or default


def get_token() -> str:
    token = get_env("MONDAY_API_TOKEN") or get_env("monday_api_token")
    if not token:
        raise RuntimeError("Missing MONDAY_API_TOKEN in .env or environment")
    return token


def get_board_id(key: str, fallback: int | None = None) -> int:
    raw = get_env(key)
    if raw:
        return int(raw)
    if fallback is not None:
        return fallback
    raise RuntimeError(f"Missing {key} in .env or environment")


DEAL_BOARD_ID = get_board_id("DEAL_BOARD_ID")
WORK_BOARD_ID = get_board_id("WORK_BOARD_ID")
MONDAY_API_TOKEN = get_token()
