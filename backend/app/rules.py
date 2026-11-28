"""Versioned, effective-dated rule catalogues loaded from JSON (ported from the motor-claim-ai blueprint)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

RULES_DIR = Path(__file__).resolve().parent / "rules"
KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"


@lru_cache
def get_rule(rule_id: str) -> dict[str, Any]:
    for path in RULES_DIR.glob("*.json"):
        data = json.loads(path.read_text())
        if data.get("rule_id") == rule_id:
            return data
    raise KeyError(f"Unknown rule catalogue {rule_id}")


def rule_version(rule_id: str) -> str:
    r = get_rule(rule_id)
    return f"{r['rule_id']}:{r['version']}"


@lru_cache
def knowledge(name: str) -> Any:
    return json.loads((KNOWLEDGE_DIR / f"{name}.json").read_text())
