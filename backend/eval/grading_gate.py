"""Accuracy gate for the grading model.

Two steps, run by .github/workflows/grading-gate.yml (nightly, and on pull
requests that touch grading code), or by hand:

    cd backend
    python -m eval.grading_gate export --out /tmp/gradeset          # needs SUPABASE_* secrets
    python -m eval.grading_gate run --data /tmp/gradeset            # needs ANTHROPIC_API_KEY for claude

`export` downloads the held-out TEST books: photos plus their real
professional grade, from users who opted in and from licensed imports. The
split is fixed by a hash of the scan id (app/accuracy.py), so these books are
never used for training.

`run` grades them with the app's current grading pipeline, reports accuracy,
and compares with the accepted baseline (eval/baselines/grading.json):

    exit 0  pass (or no baseline yet)
    exit 1  regression: worse than the baseline beyond the tolerance
    exit 3  not enough labeled test books yet (the workflow reports a skip)

Accept a new baseline only in a reviewed commit: `run ... --update-baseline`.
Each graded book is one paid API call with the claude provider; --max caps it.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.accuracy import TARGET_WITHIN_HALF, Pair, metrics, split_of

BASELINE = Path(__file__).with_name("baselines") / "grading.json"
RESULTS = Path(__file__).with_name("results")
MEDIA = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

# Allowed slack before a change counts as worse, sized for small test sets.
TOL_WITHIN_HALF = 0.05
TOL_MAE = 0.15

EXIT_PASS, EXIT_REGRESSION, EXIT_NOT_ENOUGH = 0, 1, 3


# ------------------------------------------------------------------ export


def labeled_items(sb, split: str = "test") -> list[dict]:
    """Scans with kept photos and a professional grade, in the given split."""
    outcomes = sb.table("grade_outcomes").select("*").execute().data or []
    scans = sb.table("scans").select("*").execute().data or []
    usable = {
        s["id"]: s for s in scans
        if s.get("photos") and (s.get("training_consent") or s.get("source") == "licensed")
    }
    by_comic: dict[str, list[dict]] = {}
    for s in usable.values():
        if s.get("comic_id"):
            by_comic.setdefault(s["comic_id"], []).append(s)
    items, seen = [], set()
    for o in outcomes:
        scan = usable.get(o.get("scan_id") or "")
        if scan is None and o.get("comic_id"):
            candidates = sorted(by_comic.get(o["comic_id"], []), key=lambda s: str(s.get("created_at")), reverse=True)
            scan = candidates[0] if candidates else None
        if scan is None or scan["id"] in seen or split_of(scan["id"]) != split:
            continue
        seen.add(scan["id"])
        items.append({"scan_id": scan["id"], "grader": o["grader"], "grade": float(o["grade"]), "photos": scan["photos"]})
    return items


def export(sb, out: Path, split: str = "test") -> int:
    out.mkdir(parents=True, exist_ok=True)
    labels = []
    for item in labeled_items(sb, split):
        files = {}
        for role, path in item["photos"].items():
            data = sb.storage.from_("scan-photos").download(path)
            local = out / f"{item['scan_id']}-{role}{Path(path).suffix or '.jpg'}"
            local.write_bytes(data)
            files[role] = local.name
        labels.append({"scan_id": item["scan_id"], "grader": item["grader"], "grade": item["grade"], "files": files})
    (out / "labels.json").write_text(json.dumps(labels, indent=1))
    return len(labels)


# --------------------------------------------------------------------- run


async def grade_item(data_dir: Path, item: dict, provider: str):
    from app.claude_grader import Photo, grade_with_claude
    from app.grading import estimate_report

    photos = []
    for role in ("front", "back", "spine"):
        name = item["files"].get(role)
        if name:
            p = data_dir / name
            photos.append(Photo(role, p.read_bytes(), MEDIA.get(p.suffix.lower(), "image/jpeg")))
    if provider == "claude":
        graded = await grade_with_claude(photos)
        return graded.report
    # "mock": a fixed, deterministic grade, for exercising the pipeline without cost.
    return estimate_report({"title": item["scan_id"], "issue_number": "1", "estimated_grade": 8.0})


async def evaluate(data_dir: Path, provider: str, limit: int | None) -> tuple[list[dict], list[Pair]]:
    labels = json.loads((data_dir / "labels.json").read_text())[: limit or None]
    rows, pairs = [], []
    for item in labels:
        try:
            r = await grade_item(data_dir, item, provider)
        except Exception as exc:  # a failed book counts against accuracy, never silently
            rows.append({**item, "error": str(exc)})
            pairs.append(Pair(0.5, item["grade"]))
            continue
        rows.append({**item, "ai": r.grade, "low": r.grade_low, "high": r.grade_high})
        pairs.append(Pair(r.grade, item["grade"], r.grade_low, r.grade_high))
    return rows, pairs


def compare_to_baseline(m, baseline: dict | None) -> tuple[bool, list[str]]:
    if not baseline:
        return True, ["No baseline yet: this run passes. Accept one with --update-baseline in a reviewed commit."]
    notes, ok = [], True
    if m.within_half is not None and m.within_half < baseline["within_half"] - TOL_WITHIN_HALF:
        ok = False
        notes.append(f"Within ±0.5 fell from {baseline['within_half']:.0%} to {m.within_half:.0%}.")
    if m.mae is not None and m.mae > baseline["mae"] + TOL_MAE:
        ok = False
        notes.append(f"Average error rose from {baseline['mae']:.2f} to {m.mae:.2f} grade points.")
    if ok:
        notes.append("No regression against the baseline.")
    return ok, notes


def report(m, rows, notes, provider) -> str:
    pct = lambda v: "n/a" if v is None else f"{v:.0%}"  # noqa: E731
    lines = [
        f"# Grading accuracy gate ({provider})", "",
        f"- Run at: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- Test books: {m.n}",
        f"- Within ±0.5 of the real grade: {pct(m.within_half)} (target {TARGET_WITHIN_HALF:.0%}: "
        f"{'met' if m.meets_target else 'not met'})",
        f"- Real grade inside the AI's range: {pct(m.within_range)}",
        f"- Average error: {m.mae} grade points · bias {m.bias} (positive = grades too high)",
        "", *[f"- {n}" for n in notes], "",
        "| Scan | Real | AI | Range | Error |", "|---|---|---|---|---|",
    ]
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['scan_id'][:8]} | {r['grade']} | failed: {r['error'][:60]} | | |")
        else:
            lines.append(f"| {r['scan_id'][:8]} | {r['grader'].upper()} {r['grade']} | {r['ai']} | "
                         f"{r['low']} to {r['high']} | {r['ai'] - r['grade']:+.1f} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--split", default="test", choices=["test", "train"])
    r = sub.add_parser("run")
    r.add_argument("--data", type=Path, required=True)
    r.add_argument("--provider", default="claude", choices=["claude", "mock"])
    r.add_argument("--max", type=int, default=100, help="cap on books graded (each is one paid call)")
    r.add_argument("--min-n", type=int, default=20, help="fewer labeled test books than this: skip")
    r.add_argument("--baseline", type=Path, default=BASELINE)
    r.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)

    if args.cmd == "export":
        from app.supabase_client import get_supabase

        n = export(get_supabase(), args.out, args.split)
        print(f"exported {n} labeled {args.split} books to {args.out}")
        return EXIT_PASS

    labels = json.loads((args.data / "labels.json").read_text())
    if len(labels) < args.min_n:
        print(f"Only {len(labels)} labeled test books (need {args.min_n}). Skipping until more results are recorded.")
        return EXIT_NOT_ENOUGH
    rows, pairs = asyncio.run(evaluate(args.data, args.provider, args.max))
    m = metrics(pairs)
    baseline = json.loads(args.baseline.read_text()) if args.baseline.exists() else None
    ok, notes = compare_to_baseline(m, baseline)
    RESULTS.mkdir(exist_ok=True)
    text = report(m, rows, notes, args.provider)
    (RESULTS / "grading-gate-latest.md").write_text(text)
    print(text)
    if args.update_baseline:
        args.baseline.parent.mkdir(exist_ok=True)
        args.baseline.write_text(json.dumps({**m.as_dict(), "provider": args.provider,
                                             "accepted_at": datetime.now(timezone.utc).date().isoformat()}, indent=1))
        print(f"Baseline updated: {args.baseline}")
        return EXIT_PASS
    return EXIT_PASS if ok else EXIT_REGRESSION


if __name__ == "__main__":
    sys.exit(main())
