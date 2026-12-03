"""How close AI grades are to real professional grades.

Shared by the API (GET /accuracy, the grade-outcome comparison), the accuracy
gate (eval/grading_gate.py) and the tests, so every place reports the same
numbers as the nightly SQL job in migration 007.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable, Optional

# Promotion target agreed for a new grading model: at least 80% of books
# within +/-0.5 of the real grade, on books it never trained on.
TARGET_WITHIN_HALF = 0.80
# Share of labeled books held out for testing, by a fixed hash of the scan id,
# so a book never moves between the training and the test set.
TEST_SHARE_PERCENT = 20


@dataclass(frozen=True)
class Pair:
    predicted: float
    actual: float
    low: Optional[float] = None
    high: Optional[float] = None


@dataclass(frozen=True)
class Metrics:
    n: int
    mae: Optional[float]           # mean absolute error, grade points
    within_half: Optional[float]   # share within +/-0.5
    within_range: Optional[float]  # share where the real grade fell inside the predicted range
    bias: Optional[float]          # mean (predicted - actual); positive = grades too high

    @property
    def meets_target(self) -> bool:
        return self.within_half is not None and self.within_half >= TARGET_WITHIN_HALF

    def as_dict(self) -> dict:
        return {
            "n": self.n, "mae": self.mae, "within_half": self.within_half,
            "within_range": self.within_range, "bias": self.bias, "meets_target": self.meets_target,
        }


def metrics(pairs: Iterable[Pair]) -> Metrics:
    pairs = list(pairs)
    if not pairs:
        return Metrics(0, None, None, None, None)
    n = len(pairs)
    errors = [p.predicted - p.actual for p in pairs]
    ranged = [p for p in pairs if p.low is not None and p.high is not None]
    return Metrics(
        n=n,
        mae=round(sum(abs(e) for e in errors) / n, 2),
        # 1e-9: grades are stored to one decimal; 9.7 - 9.2 must count as within 0.5
        within_half=round(sum(1 for e in errors if abs(e) <= 0.5 + 1e-9) / n, 4),
        within_range=round(sum(1 for p in ranged if p.low <= p.actual <= p.high) / len(ranged), 4) if ranged else None,
        bias=round(sum(errors) / n, 2),
    )


def split_of(scan_id: str) -> str:
    """'test' or 'train', fixed forever for a given scan id."""
    bucket = int(hashlib.sha256(str(scan_id).encode()).hexdigest()[:8], 16) % 100
    return "test" if bucket < TEST_SHARE_PERCENT else "train"
