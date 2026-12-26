"""The numbers as one array, and what "expected" means.

A cube is [measure, hour, region, product, channel]. `expected` is the average of the same hour
of the week over the last eight weeks. Holidays are left out of that average. On a holiday, it is
scaled by how far the same holiday moved the numbers last time.
"""

import re
from datetime import datetime, timedelta

import numpy as np

from app.config import CONFIG, connect

WEEK = 168
MEASURES = CONFIG["measures"]
METRICS = CONFIG["metrics"]
DIMENSIONS = CONFIG["dimensions"]


class Cube:
    def __init__(self) -> None:
        time, source = CONFIG["time"], CONFIG["source"]
        with connect() as db:
            self.start, last = db.execute(
                f"select min({time}), max({time}) from {source}"
            ).fetchone()
            self.hours = self.index(last) + 1
            self.values = {
                d: [
                    v
                    for (v,) in db.execute(
                        f"select distinct {d} from {source} order by 1"
                    ).fetchall()
                ]
                for d in DIMENSIONS
            }
            sums = ", ".join(f"sum({m})::double as {m}" for m in MEASURES)
            keys = ", ".join([time, *DIMENSIONS])
            table = db.execute(f"select {keys}, {sums} from {source} group by {keys}").fetchnumpy()
        shape = (len(MEASURES), self.hours, *(len(v) for v in self.values.values()))
        self.actual = np.zeros(shape)  # an hour with no row counts as zero
        begin = np.datetime64(self.start, "us")
        where = [
            ((table[time].astype("datetime64[us]") - begin) / np.timedelta64(1, "h")).astype(int)
        ]
        for d in DIMENSIONS:
            lookup = {v: i for i, v in enumerate(self.values[d])}
            where.append(np.array([lookup[v] for v in table[d]]))
        for i, m in enumerate(MEASURES):
            self.actual[(i, *where)] = table[m]
        self.expected = np.full(shape, np.nan)
        self.event = [self._event(self.time(h)) for h in range(self.hours)]
        self._lift: dict[tuple[str, int], np.ndarray] = {}

    def index(self, when: datetime) -> int:
        return int((when - self.start).total_seconds() // 3600)

    def time(self, hour: int) -> datetime:
        return self.start + timedelta(hours=hour)

    def _raw(self, start: int, end: int) -> np.ndarray:
        return self.actual[:, start:end]

    @staticmethod
    def _event(when: datetime) -> str | None:
        for name, dates in CONFIG["events"].items():
            if when.date() in dates:
                return name
        return None

    def usual(self, hour: int, clean) -> np.ndarray:
        """A normal hour like this one, before any holiday adjustment.

        Visits come from the same hour of the week. One hour in one small slice may have no failed
        payment at all, so everything after the visit uses the slice's rate over the whole day
        around it, shaped by how the rate of the whole store changes through that day.
        """
        exact, day = 0.0, 0.0
        weeks = 0
        for k in range(1, CONFIG["detector"]["weeks"] + 1):
            then = hour - WEEK * k
            if then < 0 or self.event[then]:
                continue
            first, last = max(then - 12, 0), min(then + 12, hour)
            block = clean(first, last)
            normal = [self.event[h] is None for h in range(first, last)]
            exact = exact + block[:, then - first]
            day = day + block[:, normal].sum(1)
            weeks += 1
        if not weeks:
            raise ValueError(f"No normal week of history before {self.time(hour)}")
        visits = exact[0] / weeks
        rate = day / np.maximum(day[0], 1e-9)
        whole, whole_day = exact.sum((1, 2, 3)), day.sum((1, 2, 3))
        shape = (whole / max(whole[0], 1e-9)) / np.maximum(
            whole_day / max(whole_day[0], 1e-9), 1e-9
        )
        return visits * rate * shape[:, None, None, None]

    def lift(self, event: str, before: int) -> np.ndarray:
        """How far this holiday moved each measure the last time it happened."""
        year = self.time(before).year
        if (event, year) not in self._lift:
            hours = [
                h for h in range(before) if self.event[h] == event and self.time(h).year < year
            ]
            if hours:
                last = max(self.time(h).year for h in hours)
                hours = [h for h in hours if self.time(h).year == last and h >= WEEK]
            usual = sum(self.usual(h, self._raw).sum((1, 2, 3)) for h in hours)
            seen = sum(self.actual[:, h].sum((1, 2, 3)) for h in hours)
            ones = np.ones(len(MEASURES))
            self._lift[event, year] = seen / np.maximum(usual, 1e-9) if hours else ones
        return self._lift[event, year]

    def set_expected(self, hour: int, clean) -> None:
        value = self.usual(hour, clean)
        if self.event[hour]:
            value = value * self.lift(self.event[hour], hour)[:, None, None, None]
        self.expected[:, hour] = value


def number(expression: str, totals: np.ndarray) -> np.ndarray:
    """Works out `attempts - orders` from the first axis of `totals`. Only + and - are allowed."""
    result, sign = 0.0, 1
    for part in re.findall(r"[+-]|\w+", expression):
        if part in "+-":
            sign = 1 if part == "+" else -1
        else:
            result = result + sign * totals[MEASURES.index(part)]
    return result
