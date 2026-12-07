"""Result and report types."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Result:
    id: str
    title: str
    status: str            # pass | warn | fail | info | skip
    detail: str = ""
    fix: str = ""
    weight: int = 1

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "status": self.status, "detail": self.detail, "fix": self.fix}


@dataclass
class ItemReport:
    label: str
    results: list[Result] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def score(self) -> int:
        got = total = 0.0
        for r in self.results:
            if r.status in ("info", "skip"):
                continue
            total += r.weight
            got += r.weight * {"pass": 1.0, "warn": 0.5}.get(r.status, 0.0)
        return round(100 * got / total) if total else 100

    @property
    def grade(self) -> str:
        s = self.score
        return "A" if s >= 90 else "B" if s >= 75 else "C" if s >= 60 else "D"

    def as_dict(self) -> dict:
        return {"label": self.label, "score": self.score, "grade": self.grade,
                "counts": {s: self.count(s) for s in ("pass", "warn", "fail", "info", "skip")},
                "results": [r.as_dict() for r in self.results if r.status != "pass"]}


@dataclass
class BatchReport:
    items: list[ItemReport] = field(default_factory=list)

    def exit_code(self, strict: bool = False) -> int:
        if any(i.count("fail") for i in self.items):
            return 1
        return 1 if strict and any(i.count("warn") for i in self.items) else 0

    def by_check(self) -> dict[str, dict[str, int]]:
        agg: dict[str, dict[str, int]] = {}
        for i in self.items:
            for r in i.results:
                if r.status in ("warn", "fail"):
                    agg.setdefault(r.id, {"warn": 0, "fail": 0})[r.status] += 1
        return agg

    def as_dict(self) -> dict:
        return {"items": [i.as_dict() for i in self.items], "by_check": self.by_check(),
                "totals": {s: sum(i.count(s) for i in self.items) for s in ("pass", "warn", "fail")}}
