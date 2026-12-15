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
import json
from concurrent.futures import ThreadPoolExecutor, as_completed

from .aggregate import aggregate, default_quorum
from .judges.base import Judge
from .protocol import ArtifactCoverage, FailedReviewer, RetryRecord, Review, ReviewRequest, Verdict


# Error types adapters raise about a reply, as opposed to failing to get one.
# Error types that mean no review came back: the request failed in transport or the provider
# answered with an HTTP error. Any other error is treated as a reply, so it is never retried.
_NO_REPLY_ERRORS = frozenset({
    "TimeoutError", "ConnectionError", "ConnectionResetError", "ConnectionRefusedError", "ConnectionAbortedError",
    "URLError", "HTTPError", "ConnectError", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout",
    "ReadError", "RemoteProtocolError",
    "APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError", "ServiceUnavailableError",
    "OverloadedError", "DeadlineExceededError", "AuthenticationError", "PermissionDeniedError", "NotFoundError",
    "BadRequestError", "ConflictError", "UnprocessableEntityError", "APIStatusError",
})


def request_digest(request: ReviewRequest) -> str:
    """Identity of the material reviewers see, independent of request IDs and timestamps."""
    material = [request.task, request.output, request.context, request.task_type, request.domain,
                [[a.name, a.content, a.media_type, a.coverage] for a in request.artifacts]]
    return hashlib.sha256(json.dumps(material, ensure_ascii=True).encode("ascii")).hexdigest()


def _replied(exc: Exception) -> bool:
    """Whether the provider had answered. Anything unrecognised counts as answered.

    Built-in adapters raise ``RuntimeError("<route> model <m>: <Type>[, HTTP n]")``
    both for transport errors and for unusable replies. Only the listed transport and
    HTTP error types count as unanswered.
    """
    if getattr(exc, "agentjury_replied", False):
        return True
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return False
    if type(exc) is RuntimeError:
        cause = str(exc).rsplit(": ", 1)[-1].split(",")[0]
        return cause not in _NO_REPLY_ERRORS
    return True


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
        reviews, failed = self._ask(self.judges, request)

        verdict = aggregate(
            request, reviews, [f.error for f in failed],
            requested=len(self.judges), quorum=self.quorum, panel_id=self.panel_id,
            requested_providers=len({j.provider for j in self.judges}),
            required_roles=self.required_roles,
        )
        verdict.failed_reviewers = failed
        verdict.request_digest = request_digest(request)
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

    def _ask(self, judges: list[Judge], request: ReviewRequest) -> tuple[list[Review], list[FailedReviewer]]:
        completed: list[tuple[int, Review]] = []
        failed: list[FailedReviewer] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(j.review, request): (i, j) for i, j in enumerate(judges)}
            for future in as_completed(futures):
                index, judge = futures[future]
                try:
                    completed.append((index, future.result()))
                except Exception as exc:  # noqa: BLE001 - one bad judge must not sink the panel
                    failed.append(FailedReviewer(config_id=judge.config_id, replied=_replied(exc),
                                                 error=f"{judge.name}: {type(exc).__name__}: {exc}"))
        # Keep judge order stable in the output regardless of who finished first.
        return [review for _, review in sorted(completed, key=lambda item: item[0])], failed

    def retryable(self, verdict: Verdict) -> list[Judge]:
        """Judges that never answered in ``verdict``."""
        silent = {f.config_id for f in verdict.failed_reviewers if not f.replied}
        return [judge for judge in self.judges if judge.config_id in silent]

    def retry(self, request: ReviewRequest, verdict: Verdict) -> tuple[list[Review], list[FailedReviewer]]:
        """Ask only the judges that never answered, about exactly the same material."""
        if verdict.panel_id != self.panel_id:
            raise ValueError("The panel differs from the one this run used. Pass the same --panel and --roles.")
        if verdict.request_digest != request_digest(request):
            raise ValueError("The task, output or context differs from what this run reviewed. Start a new review.")
        judges = self.retryable(verdict)
        if not judges:
            raise ValueError("No reviewer in this run can be retried.")
        return self._ask(judges, request)

    def merge(self, request: ReviewRequest, verdict: Verdict, reviews: list[Review],
              failed: list[FailedReviewer]) -> Verdict:
        """``verdict`` with the retried judges' results, counted again under the same rules."""
        asked = {r.config_id for r in reviews} | {f.config_id for f in failed}
        if not asked <= {judge.config_id for judge in self.retryable(verdict)}:
            raise ValueError("This run changed while its reviewers were being retried.")
        position = {judge.config_id: i for i, judge in enumerate(self.judges)}
        everyone = sorted([*verdict.reviews, *reviews], key=lambda r: position.get(r.config_id, len(position)))
        still = [f for f in verdict.failed_reviewers if f.config_id not in asked] + failed
        counted = aggregate(
            request, everyone, [f.error for f in still],
            requested=verdict.requested, quorum=verdict.quorum, panel_id=verdict.panel_id,
            requested_providers=len({j.provider for j in self.judges}), required_roles=verdict.required_roles,
        )
        for review in reviews:
            review.request_id, review.run_id, review.panel_id = verdict.request_id, verdict.run_id, verdict.panel_id
        fields = ("responded", "abstained", "up", "down", "score", "consensus", "diversity", "confidence",
                  "status", "reviews", "errors", "local_signals", "local_guard_applied", "required_unmet")
        record = RetryRecord(config_ids=sorted(asked), previous_status=verdict.status)
        return verdict.model_copy(update={
            **{name: getattr(counted, name) for name in fields},
            "failed_reviewers": still, "retries": [*verdict.retries, record]})
