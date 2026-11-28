"""LLM gateway. The model may only *summarise* structured facts for human readers — it never makes
coverage, fraud, settlement or approval decisions, and any failure falls back to the deterministic stub."""

from __future__ import annotations

import logging
from typing import Any

from ..config import get_settings
from .agentic.guardrails import numbers_grounded

log = logging.getLogger("motorclaim.llm")


def _stub_brief(f: dict[str, Any]) -> str:
    parts = [
        f"{f['loss_type'].replace('_', ' ').title()} claim on {f['vehicle']} ({f['policy_number']}).",
        f"Coverage: {f['coverage']}.",
        f"Risk tier {f['tier'] or 'n/a'} → {f['path'] or 'pending'}; estimated loss INR {f['estimated']}.",
    ]
    if f["fraud_signals"]:
        parts.append(f"{f['fraud_signals']} advisory fraud signal(s), score {f['fraud_score']} — human review only.")
    if f["net"]:
        parts.append(f"Recommended settlement INR {f['net']} ({f['pathway']}).")
    parts.append(f"Status: {f['status'].replace('_', ' ').title()}.")
    return " ".join(parts)


def adjuster_brief(facts: dict[str, Any]) -> tuple[str, str]:
    """Returns (text, model_label)."""
    s = get_settings()
    if s.llm_provider == "anthropic" and s.anthropic_api_key:
        try:  # pragma: no cover - needs network + credentials
            import anthropic

            client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=15.0)
            msg = client.messages.create(
                model=s.anthropic_model,
                max_tokens=220,
                system=(
                    "You write a 3-sentence brief for a motor insurance claims handler from structured facts. "
                    "Use only the facts given. Never decide coverage, fraud, rejection or payment; never invent numbers."
                ),
                messages=[{"role": "user", "content": str(facts)}],
            )
            text = "".join(b.text for b in msg.content if getattr(b, "text", None)).strip()
            if text and numbers_grounded(text, facts):  # a figure the facts do not contain means the brief is discarded
                return text, s.anthropic_model
            log.warning("LLM brief contained a number not in the facts; using deterministic fallback")
        except Exception as exc:  # noqa: BLE001
            log.warning("LLM brief failed, using deterministic fallback: %s", exc)
    return _stub_brief(facts), "deterministic-template-v1"
