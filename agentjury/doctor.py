"""Check the local setup without sending anything. Prints setting names, never key values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from . import __version__
from . import panel_config

KEYS = ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")


@dataclass
class Check:
    level: str  # ok, warn, fail
    text: str


def run(env_file: str, native: str, directory: Path, spec: str | None = None) -> list[Check]:
    checks = [Check("ok", f"AgentJury {__version__}")]
    checks.append(Check("ok", f"Settings file: {env_file}") if env_file
                  else Check("warn", "No .env file here or in a parent folder; using environment variables only."))
    present = [name for name in KEYS if os.environ.get(name, "").strip()]
    checks.append(Check("ok", "Keys set: " + ", ".join(present)) if present
                  else Check("warn", "No provider key is set. Set OPENROUTER_API_KEY, or use a local Ollama panel."))
    source = "option"
    if spec is None:
        spec, source = panel_config.default_panel("AGENTJURY_PANEL", native, ("accuracy", "critic"))
    origin = {"env": "from AGENTJURY_PANEL", "openrouter": "default for an OpenRouter key",
              "native": "built-in default", "option": "from --panel"}[source]
    try:
        panel = panel_config.build_panel(spec)
    except (ValueError, ImportError) as exc:
        checks.append(Check("fail", f"The review panel cannot be used ({origin}): {exc}"))
    except Exception as exc:  # noqa: BLE001 - vendor SDKs raise their own types, and may echo settings
        checks.append(Check("fail", f"The review panel cannot be used ({origin}): {type(exc).__name__}. "
                                    "Usually its provider key is missing."))
    else:
        checks.append(Check("ok", f"Review panel ({origin}): {spec}"))
        if len({judge.provider for judge in panel.judges}) < 2:
            checks.append(Check("warn", "The panel uses one provider, so its reviewers are less independent."))
    existing = directory.resolve()
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    checks.append(Check("ok", f"Verdicts are saved in {directory.resolve()}")
                  if existing.is_dir() and os.access(existing, os.W_OK)
                  else Check("fail", f"Cannot write verdicts to {directory.resolve()}"))
    checks.append(Check("ok", "Word and PDF files can be read") if find_spec("pypdf")
                  else Check("warn", 'Word files can be read; PDFs need: pip install "agentjury[documents]"'))
    if not os.environ.get("AGENTJURY_BUDGET_USD", "").strip():
        checks.append(Check("warn", "No monthly budget is set (AGENTJURY_BUDGET_USD)."))
    return checks
