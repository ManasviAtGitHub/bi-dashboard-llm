"""Normalization helpers for messy Monday data."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import re
from typing import Any


EXCEL_DATE_MIN = 35000
EXCEL_DATE_MAX = 50000


def excel_serial_to_date(value: float) -> datetime | None:
    if value < EXCEL_DATE_MIN or value > EXCEL_DATE_MAX:
        return None
    base = datetime(1899, 12, 30)
    return base + timedelta(days=float(value))


def parse_date(value: str | None) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    # numeric Excel serial
    try:
        num = float(raw)
        dt = excel_serial_to_date(num)
        if dt:
            return dt.date().isoformat()
    except Exception:
        pass
    # ISO date or other common formats
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except Exception:
            continue
    return raw


def parse_number(value: str | None) -> float | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    raw = raw.replace(",", "")
    raw = re.sub(r"[^0-9.\-]", "", raw)
    if raw in ("", "-", "."):
        return None
    try:
        return float(raw)
    except Exception:
        return None


def normalize_status(value: str | None) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    return re.sub(r"\s+", " ", raw).strip().lower()


def parse_column_value(col: dict[str, Any]) -> Any:
    col_type = col.get("type")
    text = col.get("text")
    value = col.get("value")
    if col_type == "date":
        if value:
            try:
                data = json.loads(value)
                return parse_date(data.get("date"))
            except Exception:
                pass
        return parse_date(text)
    if col_type == "numbers":
        return parse_number(text)
    if col_type == "status":
        return normalize_status(text)
    return text


def normalize_item(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"id": item.get("id"), "name": item.get("name")}
    for col in item.get("column_values", []):
        out[col.get("id")] = parse_column_value(col)
    return out
