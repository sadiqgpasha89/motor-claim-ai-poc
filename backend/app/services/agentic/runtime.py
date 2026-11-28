"""Runs a provider call, validates the result against its schema and never lets a model failure break a claim."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel

from ...config import get_settings
from .providers import HEURISTIC, AnthropicProvider, Provider

log = logging.getLogger("motorclaim.agentic")
T = TypeVar("T", bound=BaseModel)

_override: Provider | None = None


@lru_cache
def _anthropic(key: str, model: str, timeout: float) -> AnthropicProvider:
    return AnthropicProvider(api_key=key, model=model, timeout=timeout)


def get_provider() -> Provider:
    if _override is not None:
        return _override
    s = get_settings()
    if s.llm_provider == "anthropic" and s.anthropic_api_key:
        return _anthropic(s.anthropic_api_key, s.anthropic_model, s.agentic_timeout_s)
    return HEURISTIC


def set_provider(p: Provider | None) -> None:
    global _override
    _override = p


@contextmanager
def using(p: Provider) -> Iterator[None]:
    """Pins the provider for a block (seeding uses the offline provider so cold starts never call a model)."""
    global _override
    prev, _override = _override, p
    try:
        yield
    finally:
        _override = prev


def call(task: str, invoke: Callable[[Provider], Any], model_cls: type[T]) -> tuple[T, dict[str, Any]]:
    """Primary provider first; any exception, timeout or schema violation falls back to the offline provider."""
    prov = get_provider()
    meta: dict[str, Any] = {"task": task, "provider": prov.name, "model": prov.model, "fallback": False, "error": None}
    t0 = time.perf_counter()
    try:
        out = model_cls.model_validate(invoke(prov))
    except Exception as exc:  # noqa: BLE001 - a model must never be able to break the claim pipeline
        if prov is HEURISTIC:
            raise
        log.warning("agentic %s via %s failed (%s); using offline provider", task, prov.name, exc)
        meta.update(fallback=True, error=f"{type(exc).__name__}: {str(exc)[:160]}", provider=HEURISTIC.name, model=HEURISTIC.model)
        out = model_cls.model_validate(invoke(HEURISTIC))
    meta["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    return out, meta
