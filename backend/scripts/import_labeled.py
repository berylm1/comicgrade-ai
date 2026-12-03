"""Import a licensed dataset of comic photos with known professional grades.

Only for data you have the rights to use (licensed from a dealer or auction
house, with Beryl's sign-off). Photos go to the private scan-photos bucket;
each book becomes an unscored scan plus its grade outcome, so it joins the
accuracy gate's test set or the training set by the same fixed split as app data.

CSV columns (header row required):
    front,back,spine,grader,grade,cert_number,title,issue_number,publisher
`front` is required; back and spine may be empty. Photo paths are relative to
the CSV's folder. grader is cgc, cbcs or pgx; grade is a 10-point-scale step.

    cd backend
    python scripts/import_labeled.py path/to/dataset.csv --dry-run   # check only
    python scripts/import_labeled.py path/to/dataset.csv
Rows whose certificate is already recorded are skipped, so reruns are safe.
"""
from __future__ import annotations

import argparse
import csv
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.claude_grader import CGC_STEPS  # noqa: E402

MEDIA = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
GRADERS = {"cgc", "cbcs", "pgx"}


def check_row(row: dict, base: Path, line: int) -> list[str]:
    problems = []
    if not (row.get("front") or "").strip():
        problems.append(f"line {line}: front photo is required")
    for role in ("front", "back", "spine"):
        name = (row.get(role) or "").strip()
        if name:
            p = base / name
            if not p.is_file():
                problems.append(f"line {line}: {role} photo not found: {name}")
            elif p.suffix.lower() not in MEDIA:
                problems.append(f"line {line}: {role} photo must be jpg, png or webp")
    if (row.get("grader") or "").strip().lower() not in GRADERS:
        problems.append(f"line {line}: grader must be cgc, cbcs or pgx")
    try:
        if round(float(row.get("grade", "")), 1) not in CGC_STEPS:
            problems.append(f"line {line}: grade {row.get('grade')} is not a 10-point-scale step")
    except ValueError:
        problems.append(f"line {line}: grade must be a number")
    return problems


def run(sb, csv_path: Path, dry_run: bool = False) -> dict:
    base = csv_path.parent
    with csv_path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    problems = [p for i, r in enumerate(rows, start=2) for p in check_row(r, base, i)]
    if problems:
        return {"imported": 0, "skipped": 0, "problems": problems}
    if dry_run:
        return {"imported": 0, "skipped": 0, "problems": [], "would_import": len(rows)}

    imported = skipped = 0
    for row in rows:
        grader, cert = row["grader"].strip().lower(), (row.get("cert_number") or "").strip() or None
        if cert and sb.table("grade_outcomes").select("id").eq("grader", grader).eq("cert_number", cert).execute().data:
            skipped += 1
            continue
        scan_id = str(uuid.uuid4())
        photos = {}
        for role in ("front", "back", "spine"):
            name = (row.get(role) or "").strip()
            if not name:
                continue
            p = base / name
            path = f"licensed/{scan_id}/{role}{p.suffix.lower()}"
            sb.storage.from_("scan-photos").upload(
                path, p.read_bytes(), {"content-type": MEDIA[p.suffix.lower()], "upsert": "true"}
            )
            photos[role] = path
        sb.table("scans").insert(
            {"id": scan_id, "source": "licensed", "model": "unscored", "photos": photos, "training_consent": False}
        ).execute()
        sb.table("grade_outcomes").insert(
            {"scan_id": scan_id, "grader": grader, "grade": round(float(row["grade"]), 1),
             "cert_number": cert, "source": "licensed"}
        ).execute()
        imported += 1
    return {"imported": imported, "skipped": skipped, "problems": []}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="check the file and photos, change nothing")
    args = parser.parse_args()
    from app.supabase_client import get_supabase

    result = run(None if args.dry_run else get_supabase(), args.csv, args.dry_run)
    for p in result["problems"]:
        print("problem:", p)
    print({k: v for k, v in result.items() if k != "problems"})
    sys.exit(1 if result["problems"] else 0)


if __name__ == "__main__":
    main()
