"""JSON-based storage for the HIA prototype."""
import json
import os
from pathlib import Path
from typing import Any
from datetime import datetime

DATA_DIR = Path(__file__).parent / "data"


def _path(name: str) -> Path:
    return DATA_DIR / f"{name}.json"


def load(name: str) -> list[dict] | dict:
    p = _path(name)
    if not p.exists():
        return []
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def save(name: str, data: Any) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with open(_path(name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def next_id(name: str, prefix: str) -> str:
    items = load(name)
    if not items:
        return f"{prefix}-001"
    nums = []
    for item in items:
        try:
            nums.append(int(item["id"].split("-")[-1]))
        except (ValueError, KeyError):
            continue
    n = (max(nums) if nums else 0) + 1
    return f"{prefix}-{n:03d}"


def find_by_id(name: str, item_id: str) -> dict | None:
    for item in load(name):
        if item.get("id") == item_id:
            return item
    return None


def append(name: str, item: dict) -> dict:
    items = load(name)
    items.append(item)
    save(name, items)
    return item


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")
