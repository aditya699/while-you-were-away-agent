"""What a finished run knows: the incidents, and the numbers behind them."""

import json
from datetime import datetime, timedelta

import numpy as np

from app.config import CONFIG, DATA, connect
from app.cube import DIMENSIONS, MEASURES, METRICS, number
from app.detect import Monitor

RUN = DATA / "run.json"
NUMBERS = DATA / "run.npz"
CAUSES = DATA / "causes.json"


class ToolError(ValueError):
    """A question that cannot be answered, with a message that says what to ask instead."""


def save(monitor: Monitor) -> "Results":
    cube, first, last = monitor.cube, monitor.first, monitor.now
    names = list(cube.values.items())
    incidents = []
    for i in monitor.incidents:
        where = {d: v[w] for (d, v), w in zip(names, i.where, strict=True) if w < len(v)}
        incidents.append(
            {
                "id": i.id,
                "metric": i.metric,
                "where": where,
                "start": cube.time(i.start),
                "end": cube.time(i.end) if i.end is not None else None,
                "found": cube.time(i.found),
            }
        )
    events = sorted({(cube.time(h).date(), cube.event[h]) for h in range(first, last)} - {None})
    info = {
        "from": cube.time(first),
        "to": cube.time(last),
        "values": cube.values,
        "events": [{"day": d, "name": n} for d, n in events if n],
        "incidents": incidents,
    }
    RUN.write_text(json.dumps(info, indent=1, default=str), encoding="utf-8")
    np.savez_compressed(
        NUMBERS, actual=cube.actual[:, first:last], expected=cube.expected[:, first:last]
    )
    CAUSES.unlink(missing_ok=True)
    return Results()


class Results:
    def __init__(self) -> None:
        if not RUN.exists():
            raise ToolError("Nothing to read yet. Run: uv run python -m app.cli run")
        info = json.loads(RUN.read_text(encoding="utf-8"))
        self.start, self.end = (datetime.fromisoformat(info[k]) for k in ("from", "to"))
        self.values, self.events, self.incidents = info["values"], info["events"], info["incidents"]
        with np.load(NUMBERS) as saved:
            self.actual, self.expected = saved["actual"], saved["expected"]

    def _hour(self, when: str | datetime) -> int:
        try:
            when = when if isinstance(when, datetime) else datetime.fromisoformat(when)
            when = when.replace(tzinfo=None)
        except ValueError:
            raise ToolError(f"Write times like 2026-12-14 09:00, not {when!r}") from None
        hour = int((when - self.start) / timedelta(hours=1))
        return min(max(hour, 0), self.actual.shape[1])

    def _totals(self, where: dict, start, end) -> tuple[np.ndarray, np.ndarray]:
        """Measures per hour inside a slice: actual and expected."""
        cells = []
        for d in where:
            if d not in DIMENSIONS:
                raise ToolError(f"No dimension {d!r}. There are: {', '.join(DIMENSIONS)}")
        for d in DIMENSIONS:
            if d in where and where[d] not in self.values[d]:
                raise ToolError(f"No {d} {where[d]!r}. There are: {', '.join(self.values[d])}")
            at = self.values[d].index(where[d]) if d in where else None
            cells.append(slice(None) if at is None else slice(at, at + 1))
        a, b = self._hour(start), self._hour(end)
        if a >= b:
            raise ToolError(f"No data there. The run covers {self.start} to {self.end}")
        index = (slice(None), slice(a, b), *cells)
        return self.actual[index].sum((2, 3, 4)), self.expected[index].sum((2, 3, 4))

    def measure(self, metric: str, where: dict, start, end) -> dict:
        actual, expected = (x.sum(1) for x in self._totals(where, start, end))
        return self._row(metric, actual, expected)

    @staticmethod
    def _row(metric: str, actual: np.ndarray, expected: np.ndarray) -> dict:
        got, usual = value(metric, actual), value(metric, expected)
        change = None if not usual else round((got / usual - 1) * 100, 1)
        digits = 4 if METRICS.get(metric, {}).get("per") and usual < 1 else 0
        return {"actual": round(got, digits), "expected": round(usual, digits), "change_%": change}

    def split(self, metric: str, by: str, where: dict, start, end) -> dict:
        if by not in DIMENSIONS:
            raise ToolError(f"No dimension {by!r}. There are: {', '.join(DIMENSIONS)}")
        chosen = [where[by]] if by in where else self.values[by]
        return {v: self.measure(metric, {**where, by: v}, start, end) for v in chosen}

    def impact(self, where: dict, start, end) -> int:
        """Money gained or lost against what was expected, after refunds."""
        actual, expected = (x.sum(1) for x in self._totals(where, start, end))
        return round(net(actual) - net(expected))

    def series(self, metric: str, where: dict, step: int = 6) -> list[tuple[float, float]]:
        actual, expected = self._totals(where, self.start, self.end)
        blocks = range(0, actual.shape[1], step)
        return [
            tuple(value(metric, x[:, b : b + step].sum(1)) for x in (actual, expected))
            for b in blocks
        ]

    def incident(self, id: str) -> dict:
        for incident in self.incidents:
            if incident["id"] == id:
                return incident
        raise ToolError(
            f"No incident {id!r}. There are: {', '.join(i['id'] for i in self.incidents)}"
        )

    def evidence(self, id: str) -> dict:
        """Everything measured about one incident. Numbers only, no opinion about the cause."""
        incident = self.incident(id)
        where, start, end = incident["where"], incident["start"], incident["end"] or self.end
        names = [*METRICS, "orders", "revenue"]
        free = [d for d in DIMENSIONS if d not in where]
        return {
            **incident,
            "still_going_on": incident["end"] is None,
            "money_vs_expected_usd": self.impact(where, start, end),
            "all_metrics_in_this_slice": {m: self.measure(m, where, start, end) for m in names},
            f"{incident['metric']}_split_by": {
                d: self.split(incident["metric"], d, where, start, end) for d in free
            },
        }


def value(metric: str, totals: np.ndarray) -> float:
    if metric in MEASURES:
        return float(totals[MEASURES.index(metric)])
    if metric not in METRICS:
        raise ToolError(f"No metric {metric!r}. There are: {', '.join([*METRICS, *MEASURES])}")
    rule = METRICS[metric]
    top = float(number(rule["number"], totals))
    return top / max(float(number(rule["per"], totals)), 1e-9) if "per" in rule else top


def net(totals: np.ndarray) -> float:
    """Revenue, with refunded orders taken out at the average order value."""
    revenue, orders, refunds = (value(m, totals) for m in ("revenue", "orders", "refunds"))
    return revenue * (1 - refunds / max(orders, 1e-9))


def changes(start, end) -> list[dict]:
    """What the teams wrote in the change log between two times."""
    with connect() as db:
        rows = db.execute(
            "select id, time, team, note from change_log where time between ? and ? order by time",
            [start, end],
        ).fetchall()
    return [{"id": i, "time": str(t), "team": team, "note": note} for i, t, team, note in rows]


def company() -> str:
    return CONFIG["company"]
