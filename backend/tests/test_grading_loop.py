import pytest

from app.accuracy import Pair, TEST_SHARE_PERCENT, metrics, split_of
from conftest import USER_A, USER_B, add_comic
from test_routes import bearer, make_token

JPEG = ("f.jpg", b"\xff\xd8front", "image/jpeg")


def scan(client, **files):
    files = files or {"front": JPEG}
    r = client.post("/vision/grade", files=files)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------- accuracy maths


def test_metrics_match_the_sql_job():
    # Same two pairs as the Postgres test of migration 007.
    m = metrics([Pair(9.2, 9.4, 9.0, 9.4), Pair(8.0, 9.0, 7.5, 8.5)])
    assert (m.n, m.mae, m.within_half, m.within_range, m.bias) == (2, 0.6, 0.5, 0.5, -0.6)
    assert not m.meets_target


def test_half_point_boundary_counts_as_within():
    assert metrics([Pair(9.7, 9.2)]).within_half == 1.0
    assert metrics([Pair(9.8, 9.2)]).within_half == 0.0


def test_empty_metrics():
    m = metrics([])
    assert m.n == 0 and m.mae is None and not m.meets_target


def test_split_is_fixed_and_roughly_twenty_percent():
    ids = [f"scan-{i}" for i in range(5000)]
    assert [split_of(i) for i in ids[:50]] == [split_of(i) for i in ids[:50]]
    share = sum(split_of(i) == "test" for i in ids) / len(ids)
    assert abs(share - TEST_SHARE_PERCENT / 100) < 0.03


# ------------------------------------------------------------------- consent


def test_scan_is_recorded_without_photos_by_default(client, sb):
    body = scan(client)
    assert body["scan_id"] and body["photos_kept"] is False
    row = sb.rows("scans")[0]
    assert row["photos"] == {} and row["training_consent"] is False
    assert row["ai_grade"] == body["report"]["grade"]
    assert sb.objects == {}


def test_opted_in_scan_keeps_all_photos_privately(client, sb):
    assert client.put("/me/settings", json={"training_opt_in": True}).json() == {"training_opt_in": True}
    body = scan(client, front=JPEG, back=("b.jpg", b"\xff\xd8back", "image/jpeg"), spine=("s.png", b"\x89PNGspine", "image/png"))
    assert body["photos_kept"] is True
    row = sb.rows("scans")[0]
    assert set(row["photos"]) == {"front", "back", "spine"}
    assert row["photos"]["spine"].endswith("/spine.png")
    assert all(bucket == "scan-photos" for bucket, _ in sb.objects)
    assert len(sb.objects) == 3


def test_opting_out_deletes_kept_photos(client, sb):
    client.put("/me/settings", json={"training_opt_in": True})
    scan(client)
    scan(client)
    assert len(sb.objects) == 2
    client.put("/me/settings", json={"training_opt_in": False})
    assert sb.objects == {}
    assert all(r["photos"] == {} and r["training_consent"] is False for r in sb.rows("scans"))
    assert client.get("/me/settings").json() == {"training_opt_in": False}


def test_opt_out_only_touches_own_photos(client, sb):
    client.put("/me/settings", json={"training_opt_in": True}, headers=bearer(make_token(USER_B)))
    scan(client)  # user A, not opted in
    client.post("/vision/grade", files={"front": JPEG}, headers=bearer(make_token(USER_B)))
    client.put("/me/settings", json={"training_opt_in": False})  # user A opts out
    assert len(sb.objects) == 1


def test_recording_failure_never_breaks_the_scan(client, sb, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("storage down")

    client.put("/me/settings", json={"training_opt_in": True})
    monkeypatch.setattr(type(sb.storage.from_("scan-photos")), "upload", boom)
    body = scan(client)
    assert body["scan_id"] is None and body["report"]["grade"]


# ------------------------------------------------------------------ outcomes


def scanned_book(client, sb):
    body = scan(client)
    comic = client.post("/comics", json={
        "title": body["identification"]["title"], "issue_number": body["identification"]["issue_number"],
        "estimated_grade": body["report"]["grade"], "report": body["report"], "scan_id": body["scan_id"],
    }).json()
    assert sb.rows("scans")[0]["comic_id"] == comic["id"]
    return comic, body


def test_outcome_is_compared_with_the_scan(client, sb):
    comic, body = scanned_book(client, sb)
    ai = body["report"]["grade"]
    r = client.post(f"/comics/{comic['id']}/grade_outcome", json={"grader": "cgc", "grade": 9.4, "cert_number": "4012345678"})
    assert r.status_code == 201, r.text
    cmp_ = r.json()["comparison"]
    assert cmp_["ai_grade"] == ai and cmp_["difference"] == round(ai - 9.4, 1)
    assert cmp_["within_half"] == (abs(ai - 9.4) <= 0.5 + 1e-9)
    # The book is now a slabbed book with the professional grade.
    book = client.get(f"/comics/{comic['id']}").json()
    assert (book["grade_type"], book["slab_cert_number"], book["estimated_grade"]) == ("cgc", "4012345678", 9.4)
    assert client.get(f"/comics/{comic['id']}/grade_outcome").json()["grade"] == 9.4
    assert sb.rows("grade_outcomes")[0]["scan_id"] == body["scan_id"]


def test_outcome_without_a_scan_has_no_comparison(client, sb):
    comic = add_comic(sb)
    r = client.post(f"/comics/{comic['id']}/grade_outcome", json={"grader": "cbcs", "grade": 8.0})
    assert r.status_code == 201 and r.json()["comparison"] is None


@pytest.mark.parametrize("payload", [
    {"grade": 9.3},                                  # not a step on the scale
    {"grade": 11},                                   # off the scale
    {"grade": 9.4, "grader": "ebay"},               # unknown grader
    {"grade": 9.4, "cert_number": "abc123"},        # cert numbers are digits
])
def test_bad_outcomes_rejected(client, sb, payload):
    comic = add_comic(sb)
    assert client.post(f"/comics/{comic['id']}/grade_outcome", json=payload).status_code == 422


def test_duplicate_certificate_rejected(client, sb):
    a, b = add_comic(sb), add_comic(sb, title="Other")
    client.post(f"/comics/{a['id']}/grade_outcome", json={"grade": 9.4, "cert_number": "4012345678"})
    r = client.post(f"/comics/{b['id']}/grade_outcome", json={"grade": 9.4, "cert_number": "4012345678"})
    assert r.status_code == 409


def test_cannot_record_on_someone_elses_book(client, sb):
    theirs = add_comic(sb, USER_B)
    assert client.post(f"/comics/{theirs['id']}/grade_outcome", json={"grade": 9.4}).status_code == 404
    assert client.get(f"/comics/{theirs['id']}/grade_outcome").status_code == 404


def test_no_outcome_yet_is_null(client, sb):
    assert client.get(f"/comics/{add_comic(sb)['id']}/grade_outcome").json() is None


# ------------------------------------------------------------------ accuracy


def test_accuracy_reports_latest_run_per_model(client, sb):
    sb.table("accuracy_runs").insert([
        {"model": "claude:x", "run_at": "2026-12-01T06:47:00Z", "n": 10, "mae": 0.7, "within_half": 0.6, "within_range": 0.7, "bias": 0.2},
        {"model": "claude:x", "run_at": "2026-12-02T06:47:00Z", "n": 12, "mae": 0.4, "within_half": 0.83, "within_range": 0.8, "bias": 0.1},
    ]).execute()
    runs = client.get("/accuracy").json()
    assert len(runs) == 1 and runs[0]["n"] == 12 and runs[0]["meets_target"] is True
