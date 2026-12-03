# The grading data loop: consent, scan records, professional grade outcomes,
# and accuracy. See docs/grading-loop.md.

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from ..accuracy import TARGET_WITHIN_HALF, Pair, metrics
from ..auth import current_user_id
from ..claude_grader import CGC_STEPS, Photo
from ..schemas import (
    AccuracyOut,
    GradeComparison,
    GradeOutcomeIn,
    GradeOutcomeOut,
    GradeReportBody,
    TrainingSettings,
)
from ..supabase_client import get_supabase

log = logging.getLogger(__name__)
router = APIRouter(tags=["grading loop"])

PHOTO_BUCKET = "scan-photos"  # private: created by migration 007
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/heic": "heic", "image/gif": "gif"}


def _one(res) -> Optional[dict]:
    return getattr(res, "data", None) if res is not None else None


# ------------------------------------------------------------------ consent


def opted_in(sb, user_id: str) -> bool:
    row = _one(sb.table("profiles").select("training_opt_in").eq("id", user_id).maybe_single().execute())
    return bool(row and row.get("training_opt_in"))


def delete_training_photos(sb, user_id: str) -> int:
    """Remove every kept scan photo of a user. Returns how many files were removed."""
    scans = [
        s for s in (sb.table("scans").select("id, photos").eq("user_id", user_id).execute().data or [])
        if s.get("photos")
    ]
    paths = [p for s in scans for p in (s.get("photos") or {}).values()]
    for i in range(0, len(paths), 100):
        sb.storage.from_(PHOTO_BUCKET).remove(paths[i : i + 100])
    for s in scans:
        sb.table("scans").update({"photos": {}, "training_consent": False}).eq("id", s["id"]).execute()
    return len(paths)


@router.get("/me/settings", response_model=TrainingSettings)
def get_settings(user_id: str = Depends(current_user_id), sb=Depends(get_supabase)):
    return TrainingSettings(training_opt_in=opted_in(sb, user_id))


@router.put("/me/settings", response_model=TrainingSettings)
def put_settings(body: TrainingSettings, user_id: str = Depends(current_user_id), sb=Depends(get_supabase)):
    """Turn "Help improve grading" on or off. Turning it off deletes kept photos."""
    sb.table("profiles").upsert({"id": user_id}, ignore_duplicates=True).execute()
    sb.table("profiles").update(
        {
            "training_opt_in": body.training_opt_in,
            "training_opt_in_at": datetime.now(timezone.utc).isoformat() if body.training_opt_in else None,
        }
    ).eq("id", user_id).execute()
    if not body.training_opt_in:
        delete_training_photos(sb, user_id)
    return body


# -------------------------------------------------------------------- scans


def record_scan(sb, user_id: str, report: GradeReportBody, photos: list[Photo]) -> tuple[Optional[str], bool]:
    """Store the AI grade of a scan, and its photos if the user opted in.

    Never fails the scan: on any storage or database error it logs and returns
    (None, False), because the user's grade matters more than the record.
    """
    scan_id = str(uuid.uuid4())
    try:
        sb.table("profiles").upsert({"id": user_id}, ignore_duplicates=True).execute()
        consent = opted_in(sb, user_id)
        kept: dict[str, str] = {}
        if consent:
            for photo in photos:
                path = f"user/{user_id}/{scan_id}/{photo.role}.{EXT.get(photo.media_type, 'jpg')}"
                sb.storage.from_(PHOTO_BUCKET).upload(
                    path, photo.data, {"content-type": photo.media_type, "upsert": "true"}
                )
                kept[photo.role] = path
        sb.table("scans").insert(
            {
                "id": scan_id,
                "user_id": user_id,
                "source": "app",
                "model": report.source,
                "ai_grade": report.grade,
                "ai_grade_low": report.grade_low,
                "ai_grade_high": report.grade_high,
                "ai_confidence": report.confidence,
                "defects": [d.model_dump() for d in report.defects],
                "photos": kept,
                "training_consent": consent,
            }
        ).execute()
        return scan_id, bool(kept)
    except Exception:
        log.exception("could not record scan")
        return None, False


def link_scan(sb, scan_id: str, comic_id: str, user_id: str) -> None:
    sb.table("scans").update({"comic_id": comic_id}).eq("id", scan_id).eq("user_id", user_id).execute()


# ----------------------------------------------------------------- outcomes


def _latest_scan(sb, comic_id: str, user_id: str) -> Optional[dict]:
    rows = (
        sb.table("scans")
        .select("*")
        .eq("comic_id", comic_id)
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    return next((r for r in rows if r.get("ai_grade") is not None), None)


def compare(scan: Optional[dict], grade: float) -> Optional[GradeComparison]:
    if not scan:
        return None
    ai, lo, hi = float(scan["ai_grade"]), float(scan["ai_grade_low"]), float(scan["ai_grade_high"])
    m = metrics([Pair(ai, grade, lo, hi)])
    return GradeComparison(
        ai_grade=ai, ai_grade_low=lo, ai_grade_high=hi, model=scan["model"],
        difference=round(ai - grade, 1), within_half=m.within_half == 1.0, in_range=m.within_range == 1.0,
    )


def _out(comic_id: str, row: dict, scan: Optional[dict]) -> GradeOutcomeOut:
    return GradeOutcomeOut(
        comic_id=comic_id, grader=row["grader"], grade=float(row["grade"]), cert_number=row.get("cert_number"),
        graded_on=row.get("graded_on"), grader_notes=row.get("grader_notes"),
        comparison=compare(scan, float(row["grade"])),
    )


@router.post("/comics/{comic_id}/grade_outcome", response_model=GradeOutcomeOut, status_code=201)
def record_outcome(
    comic_id: str, body: GradeOutcomeIn, user_id: str = Depends(current_user_id), sb=Depends(get_supabase)
):
    """Record the professional grade a book came back with.

    The book becomes a slabbed book with that grade, and the result is paired
    with the book's latest AI scan for accuracy tracking.
    """
    from .comics import owned_comic

    owned_comic(sb, comic_id, user_id)
    if round(body.grade, 1) not in CGC_STEPS:
        raise HTTPException(status_code=422, detail="Grade must be a step on the 10-point scale, e.g. 9.8, 9.6, 9.4")
    if body.cert_number:
        dup = (
            sb.table("grade_outcomes").select("id")
            .eq("grader", body.grader).eq("cert_number", body.cert_number).execute().data
        )
        if dup:
            raise HTTPException(status_code=409, detail="That certificate number is already recorded")
    scan = _latest_scan(sb, comic_id, user_id)
    row = {
        "user_id": user_id, "comic_id": comic_id, "scan_id": scan["id"] if scan else None,
        "grader": body.grader, "grade": round(body.grade, 1), "cert_number": body.cert_number,
        "graded_on": str(body.graded_on) if body.graded_on else None, "grader_notes": body.grader_notes,
        "source": "user",
    }
    saved = sb.table("grade_outcomes").insert(row).execute().data[0]
    sb.table("comics").update(
        {"grade_type": body.grader, "slab_cert_number": body.cert_number, "estimated_grade": round(body.grade, 1)}
    ).eq("id", comic_id).eq("user_id", user_id).execute()
    return _out(comic_id, saved, scan)


@router.get("/comics/{comic_id}/grade_outcome", response_model=Optional[GradeOutcomeOut])
def get_outcome(comic_id: str, user_id: str = Depends(current_user_id), sb=Depends(get_supabase)):
    """The book's professional grade with the AI comparison, or null if none recorded."""
    from .comics import owned_comic

    owned_comic(sb, comic_id, user_id)
    rows = (
        sb.table("grade_outcomes").select("*").eq("comic_id", comic_id).eq("user_id", user_id)
        .order("created_at", desc=True).execute().data or []
    )
    if not rows:
        return None
    row = rows[0]
    scan = None
    if row.get("scan_id"):
        scan = _one(sb.table("scans").select("*").eq("id", row["scan_id"]).maybe_single().execute())
    return _out(comic_id, row, scan)


# ----------------------------------------------------------------- accuracy


@router.get("/accuracy", response_model=list[AccuracyOut])
def accuracy(_user: str = Depends(current_user_id), sb=Depends(get_supabase)):
    """Latest nightly accuracy per grading model (aggregates only, no user data)."""
    rows = sb.table("accuracy_runs").select("*").order("run_at", desc=True).limit(50).execute().data or []
    latest: dict[str, dict] = {}
    for r in rows:
        latest.setdefault(r["model"], r)
    return [
        AccuracyOut(
            **{k: r.get(k) for k in ("model", "run_at", "n", "mae", "within_half", "within_range", "bias")},
            meets_target=r.get("within_half") is not None and float(r["within_half"]) >= TARGET_WITHIN_HALF,
        )
        for r in latest.values()
    ]
