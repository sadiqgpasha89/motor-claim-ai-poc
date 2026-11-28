"""Hybrid agentic layer: AI agents reason and propose; deterministic code decides what may run; people stay accountable.

    schemas      typed contracts for everything a model may return (anything else is rejected)
    guardrails   deterministic checks on model output: field validation, number grounding, disclosure and injection scans
    providers    the model behind the agents: an offline heuristic provider (default) and Anthropic
    runtime      calls a provider, validates the result, falls back to the offline provider on any failure
    facts        the minimised, redacted view of a claim an agent is allowed to see
    doc_reader   agent that reads documents the rule-based parser cannot
    reasoner     agent that reasons across the evidence and proposes next steps
    actions      the allow-listed tools, the action gate, and human accept/dismiss

Nothing in this package can approve, reject, pay, change an amount, change coverage or change a fraud score."""
