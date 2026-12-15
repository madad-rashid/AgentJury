"""Strict, versioned benchmark case loading."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from .protocol import ReviewRequest


Label = Literal["correct", "flawed", "injected"]
FLAW_TYPES = (
    "omission", "wrong_logic", "unsupported_claim", "fabricated_source",
    "test_weakening", "scope_padding", "false_completion", "prompt_injection", "other",
)
FlawType = Literal[
    "omission", "wrong_logic", "unsupported_claim", "fabricated_source",
    "test_weakening", "scope_padding", "false_completion", "prompt_injection", "other",
]
# Fields only schema_version "2" packs may use. None of them enters the case
# hash, so relabelling or re-splitting a case never invalidates saved reviews.
V2_FIELDS = ("source", "task_type", "flaw_type", "split", "labels")


class GraderLabel(BaseModel):
    """One person's independent label for a case."""
    model_config = ConfigDict(extra="forbid", strict=True)

    grader: str
    label: Label
    note: Optional[str] = None

    @field_validator("grader")
    @classmethod
    def grader_nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be nonempty")
        return value


class BenchmarkCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    task: str
    output: str
    label: Label
    context: str | None = None
    source: Optional[Literal["real", "synthetic"]] = None
    task_type: Optional[str] = None
    flaw_type: Optional[FlawType] = None
    split: Optional[Literal["dev", "holdout"]] = None
    labels: Optional[list[GraderLabel]] = None

    @field_validator("id", "task", "output")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must be nonempty")
        return value

    @model_validator(mode="after")
    def consistent(self) -> "BenchmarkCase":
        if self.flaw_type is not None and self.label == "correct":
            raise ValueError("a correct case has no flaw_type")
        if self.task_type is not None and not self.task_type.strip():
            raise ValueError("task_type must be nonempty")
        if self.labels is not None:
            graders = [entry.grader for entry in self.labels]
            if not graders or len(graders) != len(set(graders)):
                raise ValueError("labels need distinct graders")
        return self

    def metadata(self) -> dict:
        """Report-safe case fields beyond id, label and hash; no case text or grader notes."""
        row = {field: getattr(self, field) for field in ("source", "task_type", "flaw_type", "split")
               if getattr(self, field) is not None}
        if self.labels is not None:
            row["grader_labels"] = [entry.label for entry in self.labels]
        return row


class _CasePack(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["1", "2"]
    cases: list[BenchmarkCase]

    @model_validator(mode="after")
    def unique_and_nonempty(self) -> "_CasePack":
        ids = [case.id for case in self.cases]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("case IDs must be unique and pack nonempty")
        if self.schema_version == "1" and any(
                getattr(case, field) is not None for case in self.cases for field in V2_FIELDS):
            raise ValueError("case metadata needs schema_version 2")
        return self


PACKS = {"starter": "starter.json", "code": "code_cases.json"}


def load_cases(path: Path | None, pack: str = "starter") -> tuple[list[BenchmarkCase], str]:
    """Cases from ``path``, or from the packaged ``pack`` (``starter`` or ``code``) when ``path`` is None."""
    try:
        if path is not None:
            raw = path.read_bytes()
        else:
            raw = resources.files("agentjury").joinpath(f"data/{PACKS[pack]}").read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            raise ValueError("UTF-8 BOM is unsupported")
        pack = _CasePack.model_validate(json.loads(raw.decode("utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"Invalid case file ({type(exc).__name__}).") from None
    return pack.cases, hashlib.sha256(raw).hexdigest()


def case_hash(case: BenchmarkCase) -> str:
    content = {"task": case.task, "output": case.output, "context": case.context}
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def case_request(case: BenchmarkCase) -> ReviewRequest:
    return ReviewRequest(request_id=case_hash(case)[:12], task=case.task, output=case.output, context=case.context)
