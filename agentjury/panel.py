"""
A Panel is a set of judges that review the same request independently.

Judges run concurrently. Each one sees only the ReviewRequest. A judge that
crashes (network error, malformed JSON) is recorded in `Verdict.errors`. If
fewer than `quorum` judges vote, or a multi-provider panel only hears from one
provider, the verdict status is `insufficient_jury` and votes are informational.
Roles passed as `required_roles` must be satisfied for a `verified` verdict;
see `aggregate`.
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed

from .aggregate import aggregate, default_quorum
from .judges.base import Judge
from .protocol import ArtifactCoverage, Review, ReviewRequest, Verdict


class Panel:
    def __init__(self, judges: list[Judge], quorum: int | None = None, max_workers: int | None = None,
                 required_roles: list[str] | None = None):
        if not judges:
            raise ValueError("A panel needs at least one judge.")
        identities = [judge.config_id for judge in judges]
        if len(set(identities)) != len(identities):
            raise ValueError("Duplicate judge configurations cannot cast independent votes.")
        if quorum is not None and not 1 <= quorum <= len(judges):
            raise ValueError(f"quorum must be between 1 and {len(judges)}, got {quorum}")
        required = list(dict.fromkeys(required_roles or []))
        absent = [role for role in required if role not in {judge.role for judge in judges}]
        if absent:
            raise ValueError(f"Required role(s) not on the panel: {', '.join(absent)}.")
        self.required_roles = required
        self.judges = judges
        self.quorum = quorum if quorum is not None else default_quorum(len(judges))
        self.max_workers = max_workers or len(judges)

    @property
    def panel_id(self) -> str:
        roster = "|".join(sorted(j.config_id for j in self.judges))
        return hashlib.sha256(roster.encode()).hexdigest()[:12]

    def review(self, request: ReviewRequest) -> Verdict:
        # Revalidate detached material at dispatch: callers may have edited an
        # Artifact after construction, including its content or declared hash.
        request = ReviewRequest.model_validate(request.model_dump())
        completed: list[tuple[int, Review]] = []
        errors: list[str] = []

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(j.review, request): (i, j) for i, j in enumerate(self.judges)}
            for future in as_completed(futures):
                index, judge = futures[future]
                try:
                    completed.append((index, future.result()))
                except Exception as exc:  # noqa: BLE001 - one bad judge must not sink the panel
                    errors.append(f"{judge.name}: {type(exc).__name__}: {exc}")

        # Keep judge order stable in the output regardless of who finished first.
        reviews = [review for _, review in sorted(completed, key=lambda item: item[0])]

        verdict = aggregate(
            request, reviews, errors,
            requested=len(self.judges), quorum=self.quorum, panel_id=self.panel_id,
            requested_providers=len({j.provider for j in self.judges}),
            required_roles=self.required_roles,
        )
        verdict.artifact_coverage = [
            ArtifactCoverage(artifact_id=artifact.artifact_id, name=artifact.name,
                             content_sha256=artifact.content_sha256, coverage=artifact.coverage)
            for artifact in request.artifacts
        ]
        for r in reviews:
            r.request_id = request.request_id
            r.run_id = verdict.run_id
            r.panel_id = self.panel_id
        return verdict
