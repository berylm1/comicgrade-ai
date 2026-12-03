import csv
import json
import sys
from pathlib import Path

import pytest

from app.accuracy import split_of
from eval import grading_gate as gate

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import import_labeled  # noqa: E402


def write_dataset(folder: Path, rows: list[dict]) -> Path:
    for r in rows:
        for role in ("front", "back", "spine"):
            if r.get(role):
                (folder / r[role]).write_bytes(b"\xff\xd8" + r[role].encode())
    path = folder / "set.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["front", "back", "spine", "grader", "grade", "cert_number", "title", "issue_number", "publisher"])
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in w.fieldnames})
    return path


def book(i, **extra):
    return {"front": f"f{i}.jpg", "grader": "cgc", "grade": "9.4", "cert_number": f"40100000{i:02d}", **extra}


# ------------------------------------------------------------------ importer


def test_import_checks_before_changing_anything(tmp_path, sb):
    path = write_dataset(tmp_path, [book(1), {"front": "", "grader": "ebay", "grade": "9.3"}])
    (tmp_path / "set.csv").write_text((tmp_path / "set.csv").read_text() + "missing.jpg,,,cgc,9.4,,,,\n")
    result = import_labeled.run(sb, path)
    assert result["imported"] == 0
    joined = " ".join(result["problems"])
    assert "front photo is required" in joined and "grader must be" in joined
    assert "not a 10-point-scale step" in joined and "photo not found" in joined
    assert sb.rows("scans") == []


def test_import_creates_unscored_scans_and_outcomes_and_is_rerunnable(tmp_path, sb):
    path = write_dataset(tmp_path, [book(1, back="b1.jpg"), book(2)])
    assert import_labeled.run(sb, path)["imported"] == 2
    scans = sb.rows("scans")
    assert {s["source"] for s in scans} == {"licensed"} and {s["model"] for s in scans} == {"unscored"}
    assert set(scans[0]["photos"]) == {"front", "back"}
    assert all(b == "scan-photos" and p.startswith("licensed/") for b, p in sb.objects)
    assert len(sb.rows("grade_outcomes")) == 2
    again = import_labeled.run(sb, path)
    assert again["imported"] == 0 and again["skipped"] == 2


def test_dry_run_changes_nothing(tmp_path):
    path = write_dataset(tmp_path, [book(1)])
    assert import_labeled.run(None, path, dry_run=True)["would_import"] == 1


# ---------------------------------------------------------------------- gate


def seed_labeled(sb, tmp_path, n):
    rows = [book(i) for i in range(n)]
    import_labeled.run(sb, write_dataset(tmp_path, rows))


def test_export_takes_only_the_test_split_and_consented_photos(tmp_path, sb):
    seed_labeled(sb, tmp_path, 60)
    # An app scan without consent must never be exported, even with a result.
    sb.table("scans").insert({"id": "no-consent", "source": "app", "model": "m", "photos": {"front": "x"}, "training_consent": False}).execute()
    sb.table("grade_outcomes").insert({"scan_id": "no-consent", "grader": "cgc", "grade": 9.0}).execute()
    items = gate.labeled_items(sb, "test")
    assert items and all(split_of(i["scan_id"]) == "test" for i in items)
    assert "no-consent" not in {i["scan_id"] for i in items}
    assert len(items) + len(gate.labeled_items(sb, "train")) == 60
    out = tmp_path / "export"
    n = gate.export(sb, out)
    labels = json.loads((out / "labels.json").read_text())
    assert n == len(items) and all((out / f).is_file() for l in labels for f in l["files"].values())


def test_gate_skips_without_enough_data(tmp_path):
    (tmp_path / "labels.json").write_text("[]")
    assert gate.main(["run", "--data", str(tmp_path), "--provider", "mock"]) == gate.EXIT_NOT_ENOUGH


def make_set(tmp_path, grades):
    labels = []
    for i, g in enumerate(grades):
        (tmp_path / f"s{i}-front.jpg").write_bytes(b"\xff\xd8x")
        labels.append({"scan_id": f"s{i}", "grader": "cgc", "grade": g, "files": {"front": f"s{i}-front.jpg"}})
    (tmp_path / "labels.json").write_text(json.dumps(labels))


def test_gate_passes_then_catches_a_regression(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "RESULTS", tmp_path / "results")
    baseline = tmp_path / "baseline.json"
    make_set(tmp_path, [8.0] * 20)  # the mock provider grades 8.0: perfect
    args = ["run", "--data", str(tmp_path), "--provider", "mock", "--baseline", str(baseline)]
    assert gate.main(args) == gate.EXIT_PASS  # no baseline yet
    assert gate.main(args + ["--update-baseline"]) == gate.EXIT_PASS
    assert json.loads(baseline.read_text())["within_half"] == 1.0
    make_set(tmp_path, [9.6] * 20)  # now every book is 1.6 points off
    assert gate.main(args) == gate.EXIT_REGRESSION
    assert "fell from 100% to 0%" in (tmp_path / "results" / "grading-gate-latest.md").read_text()


def test_failed_books_count_against_accuracy(tmp_path, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("API down")

    monkeypatch.setattr(gate, "grade_item", broken)
    make_set(tmp_path, [8.0] * 3)
    rows, pairs = __import__("asyncio").run(gate.evaluate(tmp_path, "claude", None))
    assert all("error" in r for r in rows) and all(p.predicted == 0.5 for p in pairs)
