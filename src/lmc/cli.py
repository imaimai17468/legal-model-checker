"""Command line interface ``lmc``.

Exit codes:
  0  completed (a ``sat`` result is not an error by itself)
  1  ``--ci`` was given and at least one check did not meet its ``expect`` status
  2  invalid model, suite, input or usage
  3  ENGINE_MISMATCH (SMT result not reproducible by the concrete evaluator)
  4  replay could not reproduce a saved result
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from lmc.checks.engine import RunConfig, run_single_suite
from lmc.diff.engine import run_diff_suite
from lmc.evaluator.concrete import evaluate, trace_to_json
from lmc.model.ast import ModelError
from lmc.model.loader import load_model
from lmc.reporting.human import render_result
from lmc.reporting.replay import replay_file

EXIT_OK, EXIT_CI, EXIT_INVALID, EXIT_MISMATCH, EXIT_REPLAY = 0, 1, 2, 3, 4


def _emit(payload: Any, fmt: str, output: str | None, human: str) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) if fmt == "json" else human
    if output:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
    print(text)


def cmd_validate(args: argparse.Namespace) -> int:
    from lmc.source.quotes import check_quotes

    status = EXIT_OK
    for path in args.models:
        m = load_model(path)
        print(f"OK {path}: {m.label} kind={m.kind} inputs={len(m.inputs)} "
              f"derived={len(m.derived)} layers={len(m.layers)} rules={len(m.rules)} "
              f"sources={len(m.sources)}")
        for w in m.warnings:
            print(f"  warning: {w}")
        if args.check_quotes:
            problems = check_quotes(m, Path(args.sources_dir))
            for p in problems:
                print(f"  quote: {p}")
            if any(p.startswith("MISMATCH") or p.startswith("MISSING") for p in problems):
                status = EXIT_INVALID
    return status


def cmd_eval(args: argparse.Namespace) -> int:
    m = load_model(args.model)
    inputs = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if "inputs" in inputs and isinstance(inputs["inputs"], dict):
        inputs = inputs["inputs"]
    res = evaluate(m, inputs)
    if not res.ok:
        print("\n".join(res.input_errors), file=sys.stderr)
        return EXIT_INVALID
    payload = {"model": {"model_id": m.model_id, "version_id": m.version_id, "kind": m.kind,
                         "sha256": m.sha256}, **trace_to_json(m, res)}
    if not res.domain_ok:
        payload["status"] = "UNSUPPORTED"
    period_note = _period_note(m, inputs)
    if period_note:
        payload["effective_period_warning"] = period_note
    human_lines = [f"{m.label}"]
    if period_note:
        human_lines.append(f"注意: {period_note}")
    if not res.domain_ok:
        human_lines.append(f"UNSUPPORTED: 入力領域外 {res.domain_violations}")
    for o in m.outputs:
        human_lines.append(f"  {o} = {payload['outputs'][o]}")
    for d in res.diagnostics:
        human_lines.append(f"  ! {d}")
    _emit(payload, args.format, args.output, "\n".join(human_lines))
    return EXIT_OK


def _period_note(m: Any, inputs: dict[str, Any]) -> str | None:
    ji = m.judgment_input
    if not ji or ji not in inputs:
        return None
    v = int(inputs[ji])
    unit = m.inputs[ji].unit
    f, t = m.effective_period.get("from"), m.effective_period.get("to")

    def as_int(s: str) -> int:
        y, mo, d = s.split("-")
        return int(y) * 100 + int(mo) if unit == "YYYYMM" else int(y + mo + d)

    if (f and v < as_int(f)) or (t and v > as_int(t)):
        return (f"{ji}={v} is outside the model's effective period {f}..{t}; the result is a "
                f"counterfactual application of this version, not a historical determination")
    return None


def _finish(results: list[dict[str, Any]], args: argparse.Namespace) -> int:
    payload = {"results": results}
    human = "\n\n".join(render_result(r) for r in results)
    _emit(payload, args.format, args.output, human)
    if any(r["status"] == "ENGINE_MISMATCH" for r in results):
        return EXIT_MISMATCH
    if args.ci and any(r.get("expectation_met") is False for r in results):
        return EXIT_CI
    return EXIT_OK


def _cfg(args: argparse.Namespace) -> RunConfig:
    return RunConfig(timeout_ms=args.timeout_ms, seed=args.seed,
                     smt2_dir=Path(args.smt2_dir) if args.smt2_dir else None,
                     comparison_mode=getattr(args, "mode", None))


def cmd_check(args: argparse.Namespace) -> int:
    m = load_model(args.model)
    results: list[dict[str, Any]] = []
    for suite in args.suite:
        results += run_single_suite(m, Path(suite), _cfg(args),
                                    set(args.only) if args.only else None)
    return _finish(results, args)


def cmd_diff(args: argparse.Namespace) -> int:
    models = {"old": load_model(args.old), "new": load_model(args.new)}
    results: list[dict[str, Any]] = []
    for suite in args.suite:
        results += run_diff_suite(dict(models), Path(suite), _cfg(args),
                                  set(args.only) if args.only else None)
    return _finish(results, args)


def cmd_replay(args: argparse.Namespace) -> int:
    status = EXIT_OK
    out = []
    for f in args.results:
        for r in replay_file(Path(f)):
            out.append(r)
            if r["status"] in ("ENGINE_MISMATCH", "BLOCKED") or (
                    args.strict and r["status"] == "MODEL_CHANGED"):
                status = EXIT_REPLAY
    human = "\n".join(
        f"[{r['status']}] {r['check_id']} (original: {r['original_status']})"
        + "".join(f"\n  ! {p}" for p in r.get("problems", []))
        + "".join(f"\n  warning: {w}" for w in r.get("warnings", []))
        for r in out
    )
    _emit({"replays": out}, args.format, args.output, human)
    return status


def cmd_fetch(args: argparse.Namespace) -> int:
    from lmc.source.egov import fetch_into_snapshot

    entry = fetch_into_snapshot(
        law_id=args.law_id,
        as_of=date.fromisoformat(args.as_of) if args.as_of else None,
        revision_id=args.revision_id, snapshot=args.snapshot,
        sources_dir=Path(args.sources_dir), manifest_path=Path(args.sources_dir) / "manifest.json",
        group=args.group,
    )
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    if entry["same_date_revisions_not_chosen"]:
        print("warning: several revisions share the enforcement date; review the choice",
              file=sys.stderr)
    return EXIT_OK


def cmd_sources(args: argparse.Namespace) -> int:
    from lmc.source.egov import verify_manifest

    problems = verify_manifest(Path(args.sources_dir) / "manifest.json", Path(args.sources_dir))
    for p in problems:
        print(p)
    if not problems:
        print("all pinned source files match the manifest")
    return EXIT_INVALID if problems else EXIT_OK


def cmd_show(args: argparse.Namespace) -> int:
    from lmc.source.xmltext import render_law

    print(render_law(Path(args.xml)))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lmc", description="Legal Model Checker")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--format", choices=["human", "json"], default="human")
        sp.add_argument("--output", help="also write the JSON result to this file")

    def solver_opts(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--timeout-ms", type=int, default=30_000)
        sp.add_argument("--seed", type=int, default=0)
        sp.add_argument("--smt2-dir", help="write the SMT-LIB2 query of every check here")
        sp.add_argument("--only", nargs="*", help="run only these check ids")
        sp.add_argument("--ci", action="store_true",
                        help="fail (exit 1) when a check does not meet its 'expect' status")

    v = sub.add_parser("validate", help="validate models and their sources")
    v.add_argument("models", nargs="+")
    v.add_argument("--check-quotes", action="store_true",
                   help="verify that quoted source text appears in the pinned source files")
    v.add_argument("--sources-dir", default="sources")
    v.set_defaults(func=cmd_validate)

    e = sub.add_parser("eval", help="evaluate a model on a concrete input")
    e.add_argument("model")
    e.add_argument("--input", required=True)
    common(e)
    e.set_defaults(func=cmd_eval)

    c = sub.add_parser("check", help="verify independent properties of one model")
    c.add_argument("model")
    c.add_argument("--suite", required=True, action="append")
    common(c)
    solver_opts(c)
    c.set_defaults(func=cmd_check)

    d = sub.add_parser("diff", help="compare two model versions on shared facts")
    d.add_argument("old")
    d.add_argument("new")
    d.add_argument("--suite", required=True, action="append")
    d.add_argument("--mode", choices=["historical", "controlled"])
    common(d)
    solver_opts(d)
    d.set_defaults(func=cmd_diff)

    r = sub.add_parser("replay", help="re-execute saved results with the concrete evaluator")
    r.add_argument("results", nargs="+")
    r.add_argument("--strict", action="store_true",
                   help="also fail when a model changed since the result was produced")
    common(r)
    r.set_defaults(func=cmd_replay)

    f = sub.add_parser("fetch", help="fetch a law revision from e-Gov API v2 (network)")
    f.add_argument("--law-id", required=True)
    f.add_argument("--as-of", help="YYYY-MM-DD; selects the revision in force on that date")
    f.add_argument("--revision-id")
    f.add_argument("--snapshot", required=True)
    f.add_argument("--group", required=True)
    f.add_argument("--sources-dir", default="sources")
    f.set_defaults(func=cmd_fetch)

    s = sub.add_parser("sources", help="verify pinned source files against the manifest")
    s.add_argument("--sources-dir", default="sources")
    s.set_defaults(func=cmd_sources)

    sh = sub.add_parser("show", help="render a pinned law XML file as text")
    sh.add_argument("xml")
    sh.set_defaults(func=cmd_show)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except (ModelError, FileNotFoundError, json.JSONDecodeError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_INVALID
    return code


if __name__ == "__main__":
    raise SystemExit(main())
