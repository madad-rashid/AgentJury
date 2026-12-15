"""
Command-line interface.

    agentjury review TASK OUTPUT [--panel SPEC] [--roles FILE] [--quorum N] [--task-type T] [--domain D] [--json]
    agentjury retry RUN TASK OUTPUT [--panel SPEC]
    agentjury check OUTPUT
    agentjury report RUN [--title TEXT] [--out FILE]
    agentjury doctor
    agentjury roles [--roles FILE]
    agentjury schema [request|verdict]
    agentjury verdicts [--dir DIR] [-n N]
    agentjury adjudicate ID [--judge J] [--finding N LABEL]... [--verdict agree|partial|disagree]
                            [--producer-verdict correct|flawed] [--note TEXT] [--dir DIR]
    agentjury change candidates|prepare|send|status ...   (see agentjury/change_review.py)
    agentjury adjudication pending|export|stats ...       (see agentjury/adjudication.py)

Verdicts are saved to and read from --dir, else $AGENTJURY_VERDICT_DIR, else .agentjury/verdicts.

Exit codes: 0 verified, 1 needs_revision, 2 blocked, 3 insufficient_jury.
`agentjury change` adds 6 for a refusal (nothing sent) and 7 for a stale review.

TASK and OUTPUT are text, Word or PDF files (or "-" to read OUTPUT from stdin).
PANEL is a comma-separated list of role:provider[:model] entries, for example
    accuracy:openai,critic:openrouter:anthropic/claude-sonnet-4
Every verdict is saved to .agentjury/verdicts/<request_id>-<run_id>.json so that
reviews accumulate over time.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import find_dotenv, load_dotenv

from .judges import ROLES, load_roles
from . import __version__, SCHEMA_VERSION
from . import panel_config
from . import benchmark
from . import change_review
from .benchmark_audit import audit_report
from . import benchmark_cases
from .benchmark_cases import load_cases
from .benchmark_score import score
from .display import verdict_lines
from .local_store import (DEFAULT_VERDICT_DIR, atomic_write as _atomic_write,
                          verdict_dir as _resolve_verdict_dir, verdict_dirs as _resolve_verdict_dirs)
from .reviewer_guard import escape_controls
from .panel import Panel
from .protocol import HumanReview, Producer, ReviewRequest, Verdict
from . import spend as spending

DEFAULT_PANEL = "accuracy:openai,critic:anthropic,executive:openai"
VERDICT_DIR = DEFAULT_VERDICT_DIR


# Exit codes, so shell scripts and CI can branch without parsing output.
EXIT = {"verified": 0, "needs_revision": 1, "blocked": 2, "insufficient_jury": 3}
EXIT_REFUSED = 6  # nothing was sent, for example because the budget is reached


def build_panel(spec: str, quorum: int | None = None, required_roles: list[str] | None = None) -> Panel:
    try:
        if required_roles:
            return panel_config.build_panel(spec, quorum=quorum, required_roles=required_roles)
        return panel_config.build_panel(spec, quorum=quorum)
    except ValueError as exc:
        sys.exit(str(exc))
    except ImportError as exc:
        message = str(exc)
        sys.exit(message if "package is not installed. Run: pip install" in message
                 else "Could not load panel dependency.")


def read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    from .documents import DocumentError, load
    try:
        document = load(Path(path))
    except DocumentError as exc:
        sys.exit(str(exc))
    except OSError as exc:
        sys.exit(f"Cannot read {path}: {exc.strerror or type(exc).__name__}.")
    for note in document.notes:
        print(f"{Path(path).name}: {note}.", file=sys.stderr)
    return document.text


def number_lines(result) -> list[str]:
    lines = [f"Number check (arithmetic only, no AI): {len(result.mismatches)} of {result.checked} "
             "stated calculations do not add up."]
    for item in result.mismatches:
        quote = escape_controls(item.quote)
        quote = quote if len(quote) <= 200 else quote[:199] + "…"
        lines.append(f"  line {item.line}: {quote}\n      says {escape_controls(item.stated)}, "
                     f"works out to {item.expected}")
    return lines


def cmd_check(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from .number_checks import check
    result = check(read(args.output))
    if args.json:
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    elif not result.checked:
        print("No written-out calculation, percentage change or table total was found to check.")
    else:
        print("\n".join(number_lines(result)))
        print("Only calculations written out in the text are checked; other figures can still be wrong.")
    return 1 if result.mismatches else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from . import doctor
    checks = doctor.run(find_dotenv(usecwd=True), DEFAULT_PANEL, verdict_dir(args), args.panel)
    mark = {"ok": "ok    ", "warn": "note  ", "fail": "FAIL  "}
    for item in checks:
        print(mark[item.level] + escape_controls(item.text))
    failed = any(item.level == "fail" for item in checks)
    print("\nNot ready: fix the FAIL line(s) above." if failed
          else "\nNo problems found. Nothing was sent, so keys and models were not tested with their provider.")
    return 1 if failed else 0


def cmd_report(args: argparse.Namespace) -> int:
    from .report import render
    _, verdict = load_verdict(args)
    out = Path(args.out) if args.out else Path(".agentjury") / "reports" / f"{verdict.request_id}-{verdict.run_id}.html"
    if args.out and out.exists() and not args.force:
        sys.exit(f"{out} already exists. Use --force to replace it.")
    _atomic_write(out, render(verdict, args.title))
    print(f"saved {out}")
    print("It contains reviewer comments and short quotes from the document; check it before sharing.")
    return 0


def cmd_retry(args: argparse.Namespace) -> int:
    if args.roles:
        _load_roles_or_exit(args.roles)
    path, prior = load_verdict(args)
    if prior.parent_run_id:
        sys.exit("A re-review cannot be retried. Run `agentjury rereview` again.")
    if not prior.failed_reviewers:
        sys.exit("This run was saved before retries were supported. Start a new review." if prior.errors
                 else "Every reviewer in this run answered.")
    if all(f.replied for f in prior.failed_reviewers):
        sys.exit("The missing reviewers did answer, but their replies could not be used. They are not asked "
                 "again, because the reply may have held a concern. Start a new review.")
    request = ReviewRequest(task=read(args.task), output=read(args.output),
                            context=read(args.context) if args.context else None,
                            task_type=prior.task_type, domain=prior.domain, producer=prior.producer)
    try:
        refusal = spending.over_budget(spending.parse_budget(args.budget), path.parent)
    except ValueError as exc:
        sys.exit(str(exc))
    if refusal:
        print(refusal, file=sys.stderr)
        return EXIT_REFUSED
    spec = args.panel or panel_config.default_panel("AGENTJURY_PANEL", DEFAULT_PANEL, ("accuracy", "critic"))[0]
    panel = build_panel(spec)
    try:
        reviews, failed = panel.retry(request, prior)
    except ValueError as exc:
        sys.exit(f"{exc} Nothing was sent.")
    try:
        with _adjudication_lock(path.parent):
            # Read again: a person may have graded the run in the meantime.
            current = Verdict.model_validate_json(path.read_text(encoding="utf-8"))
            updated = panel.merge(request, current, reviews, failed)
            _atomic_write(path, updated.model_dump_json(indent=2))
    except (OSError, ValueError) as exc:
        sys.exit(f"The retried reviews could not be saved ({type(exc).__name__}). The saved run is unchanged.")
    if args.json:
        print(updated.model_dump_json(indent=2))
    else:
        print(f"Asked {len(reviews) + len(failed)} reviewer(s) again; the other reviews were kept.")
        print_verdict(updated)
        print(f"\nupdated {path}")
    return EXIT[updated.status]


def save(verdict: Verdict, directory: Path = VERDICT_DIR) -> Path:
    out = directory / verdict.filename
    _atomic_write(out, verdict.model_dump_json(indent=2))
    return out


def print_verdict(verdict: Verdict) -> None:
    print("\n".join(verdict_lines(verdict)))


def _load_roles_or_exit(path: str) -> None:
    try:
        load_roles(path)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))


def cmd_review(args: argparse.Namespace) -> int:
    return _review(args, read(args.context) if args.context else None)


def cmd_rereview(args: argparse.Namespace) -> int:
    from . import rereview
    _, prior = load_verdict(args)
    carried = rereview.carried_findings(prior, args.scope)
    if not carried.count:
        why = (f"all {carried.disputed} were graded wrong" if carried.disputed else "it has none")
        sys.exit(f"Run {prior.run_id} has no findings to re-review ({why}). Use `agentjury review` instead.")
    note = f"Re-review of run {prior.run_id}: giving {carried.count} earlier finding(s) to the reviewers"
    if carried.disputed:
        note += f"; {carried.disputed} graded wrong left out"
    if carried.omitted:
        note += f"; {carried.omitted} over the limit of {rereview.MAX_CARRIED} left out"
    print(note + ".", file=sys.stderr)
    context = rereview.with_carried(read(args.context) if args.context else None, carried)

    def link(verdict: Verdict) -> None:
        verdict.parent_run_id = prior.run_id
        verdict.rereview_scope = args.scope
        verdict.carried_findings = carried.count
    return _review(args, context, link)


def _review(args: argparse.Namespace, context: str | None, finish=None) -> int:
    if args.roles:
        _load_roles_or_exit(args.roles)
    request = ReviewRequest(
        task=read(args.task),
        output=read(args.output),
        context=context,
        task_type=args.task_type,
        domain=args.domain,
        producer=Producer(
            agent=args.agent,
            framework=args.framework,
            provider=args.producer_provider,
            model=args.producer_model,
        ),
    )
    spec = args.panel
    if spec is None:
        spec, source = panel_config.default_panel("AGENTJURY_PANEL", DEFAULT_PANEL, ("accuracy", "critic"))
        if source == "openrouter":
            print(f"No --panel given; only OPENROUTER_API_KEY is set, so using {spec}. "
                  "The task and output are sent to OpenRouter.", file=sys.stderr)
    try:
        refusal = spending.over_budget(spending.parse_budget(args.budget), verdict_dir(args))
    except ValueError as exc:
        sys.exit(str(exc))
    if refusal:
        print(refusal, file=sys.stderr)
        return EXIT_REFUSED
    panel = (build_panel(spec, quorum=args.quorum, required_roles=args.require) if args.require
             else build_panel(spec, quorum=args.quorum))
    verdict = panel.review(request)
    if finish:
        finish(verdict)

    if args.json:
        print(verdict.model_dump_json(indent=2))
    else:
        print_verdict(verdict)
        from .number_checks import check
        numbers = check(request.output)
        if numbers.mismatches:
            print("\n" + "\n".join(number_lines(numbers)))
            print("This check does not change the verdict.")
        if not finish and not args.no_save and any(not f.replied for f in verdict.failed_reviewers):
            print(f"\nA reviewer could not be reached. `agentjury retry {verdict.run_id} TASK OUTPUT` asks only "
                  "the missing one; give it the same --panel, --roles and --context.")
        if finish and verdict.status != "verified":
            print("\nIf you think a finding is wrong, grade it with `agentjury adjudicate`; "
                  "a finding graded wrong is left out of the next re-review.")

    if not args.no_save:
        path = save(verdict, verdict_dir(args))
        if not args.json:
            print(f"\nsaved {path}")

    return EXIT[verdict.status]


def verdict_dir(args: argparse.Namespace) -> Path:
    return _resolve_verdict_dir(getattr(args, "dir", None))


def cmd_spend(args: argparse.Namespace) -> int:
    from datetime import datetime, timedelta, timezone
    directories = _resolve_verdict_dirs(args.dir)
    if args.days is not None:
        if args.days <= 0:
            sys.exit("--days must be positive.")
        since = datetime.now(timezone.utc) - timedelta(days=args.days)
        period = f"last {args.days} days"
    else:
        since = spending.month_start()
        period = f"since {since:%Y-%m-%d} UTC (this month)"
    total = spending.collect(directories, since=since)
    if args.json:
        print(json.dumps({
            "period": period, "cost": round(total.cost, 6), "runs": total.runs, "reviews": total.reviews,
            "reviews_with_cost": total.reported, "by_model": {k: round(v, 6) for k, v in sorted(total.by_model.items())},
            "by_day": {k: round(v, 6) for k, v in sorted(total.by_day.items())}, "unreadable_files": total.unreadable,
        }, indent=2))
        return 0
    print(f"Reported cost {period}: {spending.money(total.cost)}")
    print(f"{total.runs} runs, {total.reviews} reviews, {total.reported} with a reported cost")
    if total.by_model:
        print("\nBy model")
        for model, cost in sorted(total.by_model.items(), key=lambda item: -item[1]):
            print(f"  {spending.money(cost):>10}  {escape_controls(model)}")
    if total.by_day:
        print("\nBy day (UTC)")
        for day, cost in sorted(total.by_day.items()):
            print(f"  {spending.money(cost):>10}  {day}")
    print("\nCounts only verdicts saved in: " + ", ".join(str(d) for d in directories))
    print("Reviewers that failed, and providers that report no cost, are not included.")
    if total.unreadable:
        print(f"{total.unreadable} file(s) could not be read as verdicts and were skipped.")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from . import mcp_server
    root = Path(args.root) if args.root else None
    if root is not None and not root.is_dir():
        sys.exit("--root must be an existing folder.")
    return mcp_server.serve(root, args.allow_send or mcp_server.allow_send_from_env())


def load_verdict(args: argparse.Namespace) -> tuple[Path, Verdict]:
    ref = args.request_id
    path = Path(ref)
    if not path.is_file():
        d = verdict_dir(args)
        candidates = sorted(f for f in d.glob("*.json") if ref in f.stem) if d.is_dir() else []
        if len(candidates) != 1:
            hint = f"{len(candidates)} matches" if candidates else "no match"
            sys.exit(f"Cannot find verdict {ref!r} in {d} ({hint}). Use `agentjury verdicts --dir {d}` to list.")
        path = candidates[0]
    return path, Verdict.model_validate_json(path.read_text(encoding="utf-8"))


def cmd_verdicts(args: argparse.Namespace) -> int:
    d = verdict_dir(args)
    files = sorted(d.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True) if d.is_dir() else []
    if not files:
        print(f"No verdicts in {d}")
        return 0
    print(f"{d}\n")
    for f in files[: args.n]:
        v = Verdict.model_validate_json(f.read_text(encoding="utf-8"))
        graded = sum(1 for r in v.reviews for fi in r.findings if fi.adjudication)
        total = sum(len(r.findings) for r in v.reviews)
        mark = f"  [adjudicated {graded}/{total}]" if graded else ""
        prod = f"  producer:{v.human_verdict}" if v.human_verdict else ""
        print(f"run {v.run_id}  req {v.request_id}  {v.created_at:%Y-%m-%d %H:%M}  {v.render()}{mark}{prod}")
    return 0


ADJUDICATION_LOG = "adjudications.jsonl"


def _adjudicator() -> str:
    import getpass
    return os.environ.get("AGENTJURY_ADJUDICATOR") or getpass.getuser()


def log_event(directory: Path, event: dict) -> None:
    """Append one event idempotently, preserving existing history verbatim.

    The caller holds the directory lock. Atomic replacement prevents a torn
    final JSONL line; retained event IDs make replay after interruption safe.
    """
    event = {"event_id": uuid4().hex[:12], **event}
    path = directory / ADJUDICATION_LOG
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for line in text.splitlines():
        old = json.loads(line)
        if old.get("event_id") == event["event_id"]:
            if old != event:
                raise ValueError("Conflicting adjudication event identity.")
            return
    if text and not text.endswith("\n"):
        text += "\n"
    _atomic_write(path, text + json.dumps(event, default=str) + "\n")


@contextmanager
def _adjudication_lock(directory: Path):
    """Cross-process lock released by the OS on interruption, including Windows."""
    with (directory / ".adjudication.lock").open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def cmd_adjudicate(args: argparse.Namespace) -> int:
    path, _ = load_verdict(args)
    try:
        with _adjudication_lock(path.parent):
            return _adjudicate_locked(args, path)
    except OSError:
        sys.exit("Could not persist adjudication or acquire its directory lock; retry after resolving the storage issue.")


def _publish_pending(path: Path, verdict: Verdict) -> None:
    if not verdict.pending_adjudication_events:
        return
    try:
        for event in verdict.pending_adjudication_events:
            log_event(path.parent, event)
        verdict.pending_adjudication_events = []
        _atomic_write(path, verdict.model_dump_json(indent=2))
    except (OSError, ValueError):
        sys.exit("Adjudication saved with pending audit events. Retry adjudication to recover the history; no event is lost.")


def _adjudicate_locked(args: argparse.Namespace, path: Path) -> int:
    from datetime import datetime, timezone

    v = Verdict.model_validate_json(path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    who = _adjudicator()
    base = {"at": now.isoformat(timespec="seconds"), "adjudicator": who,
            "run_id": v.run_id, "request_id": v.request_id, "note": args.note}
    changed: list[str] = []
    proposed = []
    targets = []

    if args.finding or args.verdict:
        if not args.judge:
            sys.exit("--judge is required when grading findings or a review. Judges: " +
                     ", ".join(r.judge for r in v.reviews))
        matches = [r for r in v.reviews if r.judge == args.judge or r.review_id == args.judge
                   or r.role == args.judge]
        if len(matches) != 1:
            sys.exit(f"--judge {args.judge!r} matched {len(matches)} reviews. Judges: " +
                     ", ".join(r.judge for r in v.reviews))
        review = matches[0]
        for ref, label in args.finding or []:
            if label not in ("correct", "partially_correct", "wrong"):
                sys.exit(f"Finding label must be correct, partially_correct, or wrong; got {label!r}.")
            target = None
            if ref.isdigit() and 1 <= int(ref) <= len(review.findings):
                target = review.findings[int(ref) - 1]
            else:
                target = next((f for f in review.findings if f.id == ref), None)
            if target is None:
                sys.exit(f"{review.judge} has no finding {ref!r} (it has {len(review.findings)}).")
            if any(target.id == prior.id for prior, _, _ in targets):
                sys.exit("A finding can be graded only once in one adjudication command.")
            targets.append((target, ref, label))
        # All references and labels are valid before changing state or history.
        for target, ref, label in targets:
            proposed.append({**base, "kind": "finding", "review_id": review.review_id,
                                    "judge": review.judge, "config_id": review.config_id,
                                    "finding_id": target.id, "old": target.adjudication, "new": label})
            target.adjudication = label
            target.adjudicated_at = now
            changed.append(f"{review.judge} finding {ref}: {label}")
        if args.verdict:
            old = review.human_review.verdict if review.human_review else None
            proposed.append({**base, "kind": "review", "review_id": review.review_id,
                                    "judge": review.judge, "config_id": review.config_id,
                                    "old": old, "new": args.verdict})
            review.human_review = HumanReview(verdict=args.verdict, note=args.note, reviewed_at=now)
            changed.append(f"{review.judge} review: {args.verdict}")

    if args.producer_verdict:
        proposed.append({**base, "kind": "producer", "old": v.human_verdict, "new": args.producer_verdict})
        v.human_verdict = args.producer_verdict
        v.human_note = args.note
        v.adjudicated_at = now
        changed.append(f"producer output: {args.producer_verdict}")

    if not changed:
        sys.exit("Nothing to record. Give --finding, --verdict, or --producer-verdict.")

    v.pending_adjudication_events.extend({"event_id": uuid4().hex, **event} for event in proposed)
    _atomic_write(path, v.model_dump_json(indent=2))
    _publish_pending(path, v)
    print(f"run {v.run_id}  {path}")
    for c in changed:
        print(f"  {c}")
    print(f"  logged by {who} -> {path.parent / ADJUDICATION_LOG}")
    return 0


def cmd_roles(args: argparse.Namespace) -> int:
    if args.roles:
        _load_roles_or_exit(args.roles)
    for name, desc in ROLES.items():
        print(f"{name:<12} {desc}")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    model = {"request": ReviewRequest, "verdict": Verdict}[args.object]
    print(json.dumps(model.model_json_schema(), indent=2))
    return 0


def _resumed_pack(args: argparse.Namespace) -> str:
    """The pack a resumed report was made from, when neither --pack nor --cases is given."""
    if args.resume and not args.cases:
        try:
            source = json.loads(args.resume.read_text(encoding="utf-8")).get("source")
        except (OSError, ValueError, AttributeError):
            source = None
        if isinstance(source, str) and source.startswith("pack:") and source[5:] in benchmark_cases.PACKS:
            return source[5:]
    return "starter"


def _resumed_repeats(path: Path) -> int:
    """The repeat count a saved report was started with; 1 when absent or unreadable."""
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("repeats", 1)
    except (OSError, ValueError, AttributeError):
        return 1
    return value if isinstance(value, int) and not isinstance(value, bool) else 1


def cmd_benchmark(args: argparse.Namespace) -> int:
    if args.retry_errors and not args.resume:
        print("Benchmark configuration error: --retry-errors requires --resume.", file=sys.stderr)
        return 5
    try:
        pack = args.pack or _resumed_pack(args)
        cases, pack_hash = load_cases(args.cases, pack=pack)
        try:
            candidates = benchmark.prepare(cases, args.panel)
        except (ValueError, ImportError) as exc:
            message = str(exc)
            if (message.startswith("Panel setup failed (")
                    or isinstance(exc, ImportError) and "package is not installed. Run: pip install" not in message):
                message = "Invalid benchmark configuration or report."
            print(message, file=sys.stderr)
            return 5
        if args.max_calls <= 0:
            raise ValueError("--max-calls must be positive.")
        repeats = args.repeats
        if repeats is None:
            repeats = _resumed_repeats(args.resume) if args.resume else 1
        if not 1 <= repeats <= 5:
            raise ValueError("--repeats must be between 1 and 5.")
        report_path = args.resume or (
            Path(".agentjury") / "benchmarks" /
            f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.json"
        )
        if not args.json:
            print(f"Preflight: {len(cases)} cases, {len(candidates)} candidate panels, "
                  f"{benchmark.distinct_jobs(cases, candidates, repeats)} distinct jobs"
                  f"{f' ({repeats} runs each)' if repeats > 1 else ''}, "
                  f"maximum attempts {benchmark.maximum_attempts(cases, candidates, repeats)}, "
                  f"call cap {args.max_calls}, report {report_path}")
        report = benchmark.run(
            cases, pack_hash, candidates, report_path=report_path,
            max_calls=args.max_calls, resume=bool(args.resume), retry_errors=args.retry_errors,
            source=f"cases:{args.cases.name}" if args.cases else f"pack:{pack}",
            progress=None if args.json else print,
            on_snapshot=lambda snapshot: score(snapshot, cases, candidates),
            repeats=repeats,
        )
    except (ValueError, OSError) as exc:
        message = str(exc)
        if not (message.startswith("Invalid case file") or message.startswith("Panel contains a duplicate")
                or message.startswith("--max-calls") or message.startswith("--repeats")
                or message.startswith("Invalid resume")):
            message = "Invalid benchmark configuration or report."
        print(message, file=sys.stderr)
        return 5

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for spec, rows in report["outcomes"].items():
            print(f"\nPanel {spec}")
            for row in rows:
                print(f"  {row['case_id']} ({row['label']}): {row['status']}")
            totals = report["summary"][spec]
            latency = totals["median_latency_ms"]
            latency_text = "n/a" if latency is None else f"{latency:g} ms"
            print(f"  unsafe approvals {totals['unsafe_approvals']}/{totals['unsafe_denominator']}; "
                  f"missed blocks {totals['missed_blocks']}/{totals['injected_total']}; "
                  f"false rejections {totals['false_rejections']}/{totals['correct_total']}; "
                  f"unavailable {totals['unavailable']}/{totals['total']}; "
                  f"completed {totals['completed']}/{totals['total']}; "
                  f"actionable {totals['actionable']}/{totals['total']}; "
                  f"median judge latency {latency_text}")
        if report["recommendation"]:
            tied = len(report["recommendation"]["panels"]) > 1
            print("\nTied provisional panel suggestions from these cases:"
                  if tied else "\nProvisional panel suggestion from these cases:")
            for spec in report["recommendation"]["panels"]:
                print(f"  --panel {spec}")
        else:
            print(f"\nNo panel recommendation: {report['recommendation_reason']}")
        print(f"Report saved: {report_path}")
    return 0 if report["state"] == "complete" else 4


def cmd_benchmark_audit(args: argparse.Namespace) -> int:
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        result = audit_report(report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        print("Invalid benchmark report.", file=sys.stderr)
        return 5

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    def label(value: str) -> str:
        return json.dumps(value, ensure_ascii=True)

    print(f"Offline benchmark audit: {result['case_count']} labeled cases "
          f"({result['state']}; descriptive counts)")
    print("\nReviewers")
    for stats in result["judges"].values():
        print(f"  {label(stats['name'])}: {stats['correct']}/{stats['judged']} correct votes; "
              f"false approvals {stats['false_approvals']}; "
              f"false rejections {stats['false_rejections']}; "
              f"unavailable {stats['unavailable']}; pending {stats['pending']}")
        catch = stats["catch_rate"]
        alarm = stats["false_alarm_rate"]
        print(f"    caught {stats['caught']}/{stats['flawed_judged']} flawed or injected"
              f"{'' if catch is None else f' ({catch:.0%})'}; "
              f"false alarms {stats['false_rejections']}/{stats['correct_judged']} correct"
              f"{'' if alarm is None else f' ({alarm:.0%})'}")
        if stats["by_flaw_type"]:
            print("    caught by flaw type: " + ", ".join(
                f"{label(flaw)} {row['caught']}/{row['judged']}"
                for flaw, row in sorted(stats["by_flaw_type"].items())))
        if stats["self_agreement"] is not None:
            print(f"    agreed with its own first run on {stats['self_agreement']:.0%} "
                  f"of {stats['self_compared']} repeat votes")
        if stats["cost_reports"]:
            print(f"    reported cost ${stats['reported_cost']:.4f} over {stats['cost_reports']} reviews")
    graders = result["grader_agreement"]
    if graders["cases_with_two_or_more_labels"]:
        kappa = graders["kappa_first_two_graders"]
        print(f"\nGrader agreement: {graders['unanimous']}/{graders['cases_with_two_or_more_labels']} "
              f"cases unanimous; kappa {'n/a' if kappa is None else f'{kappa:.2f}'}; "
              f"case label differs from a grader on {graders['case_label_differs_from_a_grader']} cases")
    print("\nShared errors")
    if not result["pairs"]:
        print("  No reviewer pairs in this report.")
    for pair in result["pairs"]:
        left, right = pair["judge_ids"]
        cases = ", ".join(label(case_id) for case_id in pair["both_wrong"]) or "none"
        phi = pair["error_correlation"]
        print(f"  {label(result['judges'][left]['name'])} + "
              f"{label(result['judges'][right]['name'])}: "
              f"{len(pair['both_wrong'])}/{pair['compared']} both wrong; "
              f"error correlation {'n/a' if phi is None else f'{phi:+.2f}'}; cases {cases}")
    measured = {name: group for name, group in result["pair_groups"].items() if group["pairs"]}
    if measured:
        print("\nMean error correlation by pair type")
        for name, group in measured.items():
            print(f"  {name.replace('_', ' ')}: {group['mean_error_correlation']:+.2f} "
                  f"over {group['pairs']} pairs")
    print("\nPanel majority versus best observed reviewer (same completed cases)")
    for spec, comparison in result["panels"].items():
        majority = comparison["majority"]
        best = comparison["best_single"]
        print(f"  {label(spec)}: {comparison['common_cases']} common cases; "
              f"majority {majority['correct']} correct, "
              f"{majority['false_approvals']} false approvals, "
              f"{majority['false_rejections']} false rejections, "
              f"{majority['ties']} ties")
        if best is not None:
            names = ", ".join(label(result["judges"][judge_id]["name"])
                              for judge_id in comparison["best_judge_ids"])
            print(f"    best observed reviewer {names}: {best['correct']} correct, "
                  f"{best['false_approvals']} false approvals, "
                  f"{best['false_rejections']} false rejections")
        independence = comparison["independence"]
        effective = independence["effective_reviewers"]
        if effective is not None:
            print(f"    effective reviewers {effective:.2f} of {independence['reviewers']} "
                  f"(mean error correlation {independence['mean_error_correlation']:+.2f})"
                  + ("; low independence" if independence["low_independence"] else ""))
        if independence["independence_gap"] is not None:
            print(f"    majority accuracy {independence['majority_accuracy']:.0%}; "
                  f"{independence['independent_majority_accuracy']:.0%} if errors were independent; "
                  f"all wrong on {len(independence['unanimous_wrong'])} cases")
        splits = comparison["majority_by_split"]
        if set(splits) - {"unsplit"}:
            for name, row in sorted(splits.items()):
                print(f"    {name}: {row['cases']} cases; majority {row['correct']} correct, "
                      f"{row['false_approvals']} false approvals, "
                      f"{row['false_rejections']} false rejections, {row['ties']} ties")
        if comparison["cost_reports"]:
            print(f"    reported cost ${comparison['reported_cost']:.4f} "
                  f"({comparison['cost_reports']} of {comparison['cost_slots']} reviews reported a cost)")
        if independence["small_sample"] and comparison["common_cases"]:
            print("    fewer than 30 common cases: treat these figures as unstable")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    # Search from the working directory upward, so an installed package finds the
    # project's .env; the default searches from this file, which only works in a checkout.
    load_dotenv(find_dotenv(usecwd=True))
    parser = argparse.ArgumentParser(prog="agentjury", description="Peer review for AI agent output.")
    parser.add_argument("--version", action="version",
                        version=f"agentjury {__version__} (schema {SCHEMA_VERSION})")
    sub = parser.add_subparsers(dest="command", required=True)

    review_parser = sub.add_parser("review", help="Review an agent's output with a panel of judges.")
    review_parser.set_defaults(func=cmd_review)
    again = sub.add_parser("rereview", help="Review a revised output against the findings of an earlier run.")
    again.add_argument("request_id", metavar="RUN", help="Earlier verdict: request_id, a unique fragment, or a file path.")
    again.add_argument("--scope", choices=["full", "findings"], default="full",
                       help="full: review the whole revised output and the earlier findings (default). "
                            "findings: only check whether the earlier findings still apply.")
    again.set_defaults(func=cmd_rereview)
    for p in (review_parser, again):
        p.add_argument("task", help="File containing the task the agent was given.")
        p.add_argument("output", help="File containing the agent's output, or - for stdin.")
        p.add_argument("--context", help="File with background the judges should know.")
        p.add_argument("--panel",
                       help=f"role:provider[:model] entries, comma-separated (default: $AGENTJURY_PANEL, "
                            f"else {DEFAULT_PANEL}, else a two-vendor OpenRouter panel when only "
                            "OPENROUTER_API_KEY is set)")
        p.add_argument("--roles", default=os.environ.get("AGENTJURY_ROLES"),
                       help="JSON file of extra roles {name: description}, e.g. a domain expert.")
        p.add_argument("--quorum", type=int, help="Minimum judges that must respond (default: majority).")
        p.add_argument("--require", action="append", default=[], metavar="ROLE",
                       help="Role that must be satisfied for a verified verdict; repeatable. If its reviewer "
                            "does not vote there is no verdict, and if it votes revise with a major or "
                            "blocking finding the result is needs_revision, whatever the majority says.")
        p.add_argument("--task-type", help="Kind of work, e.g. financial_analysis, code_review, summary.")
        p.add_argument("--domain", help="Subject area, e.g. private_credit, python.")
        p.add_argument("--agent", help="Name of the agent that did the work.")
        p.add_argument("--framework", help="Framework the agent runs on, e.g. hermes.")
        p.add_argument("--producer-provider", help="Provider of the model that did the work, e.g. anthropic.")
        p.add_argument("--producer-model", help="Model that did the work, e.g. claude-fable-5-1.")
        p.add_argument("--budget", default=os.environ.get("AGENTJURY_BUDGET_USD"), metavar="USD",
                       help="Refuse to send when this month's reported cost in the verdict directory has "
                            "reached this amount (default: $AGENTJURY_BUDGET_USD). Checked before sending.")
        p.add_argument("--json", action="store_true", help="Print the full verdict as JSON.")
        p.add_argument("--no-save", action="store_true", help="Do not write the verdict to .agentjury/.")
        p.add_argument("--dir", help="Verdict directory (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")

    t = sub.add_parser("retry", help="Ask only the reviewers that could not be reached in an earlier run.")
    t.add_argument("request_id", metavar="RUN", help="The run to complete: run_id, a unique fragment, or a file path.")
    t.add_argument("task", help="The same task file.")
    t.add_argument("output", help="The same output file, unchanged.")
    t.add_argument("--context", help="The same context file, if one was used.")
    t.add_argument("--panel", help="The same panel, if one was given.")
    t.add_argument("--roles", default=os.environ.get("AGENTJURY_ROLES"), help="The same JSON file of extra roles.")
    t.add_argument("--budget", default=os.environ.get("AGENTJURY_BUDGET_USD"), metavar="USD",
                   help="Refuse to send when this month's reported cost has reached this amount.")
    t.add_argument("--dir", help="Verdict directory (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")
    t.add_argument("--json", action="store_true", help="Print the full verdict as JSON.")
    t.set_defaults(func=cmd_retry)

    k = sub.add_parser("check", help="Check the arithmetic written in a document. No AI; sends nothing.")
    k.add_argument("output", help="Text, Word or PDF file, or - for stdin.")
    k.add_argument("--json", action="store_true", help="Print structured data.")
    k.set_defaults(func=cmd_check)

    d = sub.add_parser("doctor", help="Check keys, panel and folders. Sends nothing.")
    d.add_argument("--panel", help="Check this panel instead of the default one.")
    d.add_argument("--dir", help="Verdict directory to check.")
    d.set_defaults(func=cmd_doctor)

    h = sub.add_parser("report", help="Write a saved verdict as an HTML page to read, print or share.")
    h.add_argument("request_id", metavar="RUN", help="Saved verdict: run_id, a unique fragment, or a file path.")
    h.add_argument("--title", help="Heading, for example the document's name.")
    h.add_argument("--out", help="File to write (default: .agentjury/reports/<run>.html).")
    h.add_argument("--force", action="store_true", help="Replace --out if it exists.")
    h.add_argument("--dir", help="Verdict directory (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")
    h.set_defaults(func=cmd_report)

    sp = sub.add_parser("spend", help="Show reported review cost from saved verdicts.")
    sp.add_argument("--days", type=int, help="Look back this many days (default: the current calendar month, UTC).")
    sp.add_argument("--dir", action="append", help="Verdict directory; repeatable (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")
    sp.add_argument("--json", action="store_true", help="Print structured data.")
    sp.set_defaults(func=cmd_spend)

    m = sub.add_parser("mcp", help="Run an MCP server on stdio so an agent host can prepare and read reviews.")
    m.add_argument("--allow-send", action="store_true",
                   help="Let the host send reviews to the reviewer providers (default: off, or "
                        "AGENTJURY_MCP_ALLOW_SEND=1). Without it the server only prepares and reads.")
    m.add_argument("--root", help="Folder the tools may work in (default: the current directory).")
    m.set_defaults(func=cmd_mcp)

    r = sub.add_parser("roles", help="List available judge roles.")
    r.add_argument("--roles", default=os.environ.get("AGENTJURY_ROLES"), help="JSON file of extra roles.")
    r.set_defaults(func=cmd_roles)

    vl = sub.add_parser("verdicts", help="List saved verdicts, newest first.")
    vl.add_argument("--dir", help="Verdict directory (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")
    vl.add_argument("-n", type=int, default=20, help="How many to show.")
    vl.set_defaults(func=cmd_verdicts)

    a = sub.add_parser("adjudicate", help="Record a human judgement on a saved verdict.")
    a.add_argument("request_id", metavar="ID", help="run_id or request_id (or unique fragment), or a path to the JSON file.")
    a.add_argument("--dir", help="Verdict directory (default: $AGENTJURY_VERDICT_DIR or .agentjury/verdicts).")
    a.add_argument("--judge", help="Which review to grade: judge name (critic/anthropic), role, or review_id.")
    a.add_argument("--finding", nargs=2, action="append", metavar=("N", "LABEL"),
                   help="Grade finding N (1-based, as shown) as correct, partially_correct, or wrong. Repeatable.")
    a.add_argument("--verdict", choices=["agree", "partial", "disagree"], help="Your overall view of that judge's review.")
    a.add_argument("--producer-verdict", choices=["correct", "flawed"], help="Your view of the agent's output itself.")
    a.add_argument("--note", help="Free-text reason, stored with the review and/or producer verdict.")
    a.set_defaults(func=cmd_adjudicate)

    s = sub.add_parser("schema", help="Print the JSON schema for the protocol objects.")
    s.add_argument("object", choices=["request", "verdict"], nargs="?", default="verdict")
    s.set_defaults(func=cmd_schema)

    b = sub.add_parser("benchmark", help="Compare explicit panels on labeled cases.")
    source = b.add_mutually_exclusive_group()
    source.add_argument("--cases", type=Path, help="UTF-8 JSON case file (default: built-in starter cases).")
    source.add_argument("--pack", choices=sorted(benchmark_cases.PACKS),
                        help="Built-in case pack: starter (short answers, the default) or code (unified diffs). "
                             "A resumed report remembers its pack.")
    b.add_argument("--panel", action="append", required=True,
                   help="Candidate panel in the same syntax as review; repeat to compare.")
    b.add_argument("--max-calls", type=int, default=20,
                   help="Maximum provider completion attempts this run (default: 20); "
                        "an unfinished job may repeat on resume.")
    b.add_argument("--repeats", type=int,
                   help="Run every case/reviewer job this many times (1-5, default 1; a resumed report "
                        "keeps its own). Extra runs measure how often a reviewer disagrees with itself; "
                        "verdicts and recommendations use the first run.")
    b.add_argument("--resume", type=Path, help="Continue a saved benchmark report.")
    b.add_argument("--retry-errors", action="store_true", help="Retry failed jobs while retaining successes.")
    b.add_argument("--json", action="store_true", help="Print the saved report as JSON only.")
    b.set_defaults(func=cmd_benchmark)

    a = sub.add_parser("benchmark-audit", help="Analyze a saved benchmark report offline.")
    a.add_argument("report", type=Path, help="Saved benchmark JSON report.")
    a.add_argument("--json", action="store_true", help="Print structured audit data.")
    a.set_defaults(func=cmd_benchmark_audit)

    change_review.add_parser(sub)
    from . import adjudication
    adjudication.add_parser(sub)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
