# The grading loop: getting from estimates to CGC-level grades

ComicGrade AI's grades get better by measuring themselves against real professional grades, on a loop. This page explains the loop, what it measures, how a new grading model earns its way into the app, and the roadmap to a defect-detection model.

## What's realistic

A CGC grader holds the book: they check interior pages and page quality, look for restoration under special lights, and feel for pressing. Photos can't capture those. What a model *can* learn is the visible defects a grader sees (spine stress, corner wear, creases, scuffs, tears, color breaks) and the likely professional grade as a range.

The app always calls its result an **estimate on the 10-point grading scale**. It is not affiliated with CGC, CBCS or PGX and never calls its result a "CGC grade".

## The loop

```
 scan ──► AI grade recorded ──► (opted in) photos kept privately
   │
   └─► book saved ──► later: owner records the professional grade (CGC/CBCS/PGX)
                                   │
          ┌────────────────────────┘
          ▼
   photos + real grade = labeled example ──► fixed split: 80% train / 20% test
          │                                              │
          ▼                                              ▼
   nightly accuracy job (Supabase)            accuracy gate (GitHub Actions):
   AI vs real, per model                       re-grade the test books with the
                                               current code; fail if worse
          │                                              │
          └──────────► better grading model ◄────────────┘
                       (promoted only if it passes the gate)
```

| Piece | Where |
|---|---|
| Scan records, results, private photo bucket, nightly accuracy job | `supabase/migrations/007_grading_loop.sql` |
| Consent, scan recording, recording results, accuracy API | `backend/app/routers/grading_loop.py` |
| Accuracy maths and the fixed train/test split | `backend/app/accuracy.py` |
| Accuracy gate | `backend/eval/grading_gate.py`, `.github/workflows/grading-gate.yml` |
| Licensed dataset importer | `backend/scripts/import_labeled.py` |
| App: consent setting, "Got it graded?" card | `SettingsScreen.tsx`, `GradeOutcomeCard.tsx` |

## Consent

- **Off by default.** Settings → **Help improve grading**.
- When on, each scan's photos (front, back and spine) go to the private `scan-photos` bucket. Only the server can read it.
- When off, no photos are kept, and turning it off **deletes every photo kept so far**.
- The AI grade itself is always recorded: comparing it with a real result needs no photos.
- Only opted-in and licensed photos ever enter the test or training sets.

## Measuring

| Measure | Meaning |
|---|---|
| **Within ±0.5** | Share of books whose AI grade is within half a point of the real grade. **Target: 80%** on books the model never trained on. |
| Real grade in range | Share where the real grade fell inside the AI's likely range. |
| Average error | Mean distance from the real grade, in grade points. |
| Bias | Positive means the AI grades too high on average. |

- **Nightly (06:47 UTC):** Supabase records these per model in `accuracy_runs`. `GET /accuracy` shows the latest.
- **Accuracy gate:** runs nightly and on any pull request that changes grading code. It re-grades the held-out test books and **fails if within ±0.5 drops by more than 5 points, or average error rises by more than 0.15**, compared with the accepted baseline (`backend/eval/baselines/grading.json`). It reports a skip until there are 20 labeled test books.

## Ground truth

1. **Users record results.** A raw book that was scanned, then sent to CGC, CBCS or PGX. The owner opens it and taps **Record the grade**, choosing the grading company, the grade and optionally the certificate number. The book becomes a slabbed book, and the app shows how close the estimate was.
2. **Licensed data,** with Beryl's sign-off only: `python scripts/import_labeled.py dataset.csv --dry-run`, then without `--dry-run`. The CSV format is in the script.

## Roadmap to a defect-detection model

Each step ships only if the accuracy gate shows it beats the model before it.

| Phase | When | What |
|---|---|---|
| **0, now** | | Claude grades each area from the photos; the loop collects labeled examples. |
| **1, calibration** | about 100 labeled books | Learn Claude's systematic errors (for example "grades spine wear too gently") from the training set and correct for them. Cheap, and often the biggest early gain. |
| **2, defect detector** | about 1,000 labeled books, some with marked-up defects | A vision model that finds and measures each defect (spine ticks, creases, corner blunting, tears, color breaks), plus a grade model built on those measurements. Defect markup is drafted by Claude and checked by a person. Runs on the server. |
| **3, capture guidance** | after phase 2 | On-device checks while photographing (glare, angle, focus, and an angled "raking light" shot that shows creases), because better photos mean better grades. |

**Promotion rule:** a new model replaces the current one only when it reaches **80% within ±0.5** on the held-out test books and beats the current model there.

## Setup checklist

- [ ] Run `supabase/migrations/007_grading_loop.sql` in the Supabase SQL editor.
- [ ] Optional, to switch on the GitHub accuracy gate: add the repository secrets `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `ANTHROPIC_API_KEY` (GitHub → Settings → Secrets and variables → Actions). Each nightly run grades up to 100 test books, one paid API call each.
- [ ] Once 20 or more test books exist, accept a first baseline in a reviewed commit: `python -m eval.grading_gate run --data <export> --update-baseline`.
