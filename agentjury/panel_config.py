"""Shared panel syntax for the CLI and framework integrations."""

from __future__ import annotations

from .judges import (
    ROLES,
    anthropic_judge,
    compatible_judge,
    ollama_judge,
    openai_judge,
    openrouter_judge,
)
import os

from .panel import Panel

# Used when no panel is given, no native vendor key pair is set, and an
# OpenRouter key is: one key, two independent vendors.
OPENROUTER_MODELS = ("openai/gpt-6.1-sol", "anthropic/claude-sonnet-5.5")


def _has(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def default_panel(env_var: str, native: str, roles: tuple[str, str]) -> tuple[str, str]:
    """Choose the panel when ``--panel`` is not given. Returns (spec, source).

    Order: the environment variable; the native default when both vendor keys
    are set; a two-vendor OpenRouter panel when only an OpenRouter key is set;
    otherwise the native default, which then reports the missing keys.
    """
    configured = os.environ.get(env_var, "").strip()
    if configured:
        return configured, "env"
    if _has("OPENAI_API_KEY") and _has("ANTHROPIC_API_KEY"):
        return native, "native"
    if _has("OPENROUTER_API_KEY"):
        spec = ",".join(f"{role}:openrouter:{model}" for role, model in zip(roles, OPENROUTER_MODELS))
        return spec, "openrouter"
    return native, "native"


def build_panel(spec: str, quorum: int | None = None, required_roles: list[str] | None = None) -> Panel:
    """Parse comma-separated ``role:provider[:model]`` entries."""
    factories = {
        "openai": openai_judge,
        "anthropic": anthropic_judge,
        "openrouter": openrouter_judge,
        "ollama": ollama_judge,
        "compatible": compatible_judge,
    }
    judges = []
    for raw in spec.split(","):
        item = raw.strip()
        if not item:
            continue
        fields = [part.strip() for part in item.split(":", 2)]
        if len(fields) not in (2, 3) or not all(fields):
            raise ValueError(f"Bad panel entry {item!r}. Use role:provider[:model].")
        role, provider = fields[:2]
        model = fields[2] if len(fields) == 3 else None
        if role not in ROLES:
            raise ValueError(f"Unknown role {role!r}. Known roles: {', '.join(sorted(ROLES))}")
        if provider not in factories:
            raise ValueError(f"Unknown provider {provider!r}. Known providers: {', '.join(factories)}")
        if model is None and provider == "compatible":
            raise ValueError(f"The {provider} provider requires an explicit model in the panel entry.")
        judges.append(factories[provider](role, model))
    return Panel(judges, quorum=quorum, required_roles=required_roles)
