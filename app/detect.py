"""Finds what moved, and drills down to where.

For each metric and every possible slice (West, Headphones, West x Headphones x App, everything...)
it asks: how surprising is this number, given what was expected? The most surprising slice is the
place to look. A slice that is too wide mixes in normal numbers, and one that is too narrow leaves
out some of the problem, so both score lower than the right one. This is Kulldorff's scan
statistic, first used to find outbreaks of disease.

Once an incident is found, its slice is painted over with the expected numbers and the search runs
again. That is how it finds a second problem hiding behind a bigger one, and how last week's
incident stays out of next week's "expected".
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from app.config import CONFIG
from app.cube import DIMENSIONS, METRICS, Cube, number

SET = CONFIG["detector"]
Slice = tuple[int, ...]  # one position per dimension; the last position means "all"


@dataclass
class Incident:
    metric: str
    where: Slice
    start: int
    found: int
    end: int | None = None  # None: still going on
    effect: float = 0.0
    score: float = 0.0
    id: str = field(default="")


def with_totals(array: np.ndarray) -> np.ndarray:
    """Adds an "all" position to the end of every dimension."""
    for axis in range(-len(DIMENSIONS), 0):
        array = np.concatenate([array, array.sum(axis, keepdims=True)], axis)
    return array


def compare(metric: str, actual: np.ndarray, expected: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What we got and what we should have got, for each cell. Rates use today's own traffic, so
    a change in the mix of visitors is not mistaken for a change in the rate."""
    rule = METRICS[metric]
    got, usual = number(rule["number"], actual), number(rule["number"], expected)
    if "per" not in rule:
        return got, usual
    base = number(rule["per"], actual)
    rate = usual / np.maximum(number(rule["per"], expected), 1e-9)
    if rule.get("size"):  # money: count it in average orders
        return got / np.maximum(rate, 1e-9), base
    return got, base * rate


def surprise(got: np.ndarray, usual: np.ndarray) -> np.ndarray:
    """Poisson log-likelihood ratio. Zero when got == usual, and grows with size and evidence."""
    usual = np.maximum(usual, 1e-9)
    ratio = np.maximum(got, 1e-9) / usual
    return got * np.log(ratio) - (got - usual)


class Monitor:
    """Reads one hour at a time and never looks ahead."""

    def __init__(self, cube: Cube, start: datetime) -> None:
        self.cube = cube
        self.incidents: list[Incident] = []
        self.first = self.now = cube.index(start)
        self.all: Slice = tuple(len(v) for v in cube.values.values())
        self.pending: set[str] = set()
        for hour in range(self.first - 48, self.first):
            cube.set_expected(hour, self.clean)

    def cells(self, where: Slice) -> tuple:
        return tuple(
            slice(None) if w == a else slice(w, w + 1) for w, a in zip(where, self.all, strict=True)
        )

    def clean(self, start: int, end: int, but: Incident | None = None) -> np.ndarray:
        """The actual numbers, with known incidents painted over."""
        result = self.cube.actual[:, start:end].copy()
        for incident in self.incidents:
            a = max(start, incident.start)
            b = min(end, incident.end if incident.end is not None else end)
            if incident is not but and a < b:
                spot = (slice(None), slice(a - start, b - start), *self.cells(incident.where))
                source = (slice(None), slice(a, b), *self.cells(incident.where))
                result[spot] = self.cube.expected[source]
        return result

    def totals(self, start: int, end: int, but: Incident | None = None):
        """Actual and expected for each cell, added up over some hours."""
        return self.clean(start, end, but).sum(1), self.cube.expected[:, start:end].sum(1)

    def least(self, start: int, end: int) -> float:
        """The smallest change worth reporting in these hours."""
        holiday = any(self.cube.event[start:end])
        return SET["holiday_min_effect" if holiday else "min_effect"]

    def scan(self, metric: str, totals: tuple, least: float) -> np.ndarray:
        """The surprise of every slice at once."""
        got, usual = (with_totals(x) for x in compare(metric, *totals))
        effect = got / np.maximum(usual, 1e-9) - 1
        return np.where(np.abs(effect) >= least, surprise(got, usual), 0)

    def tick(self) -> list[tuple[str, Incident]]:
        """Reads the next hour. Returns ("new" or "over", incident)."""
        self.cube.set_expected(self.now, self.clean)
        self.now += 1
        news = [("over", i) for i in self.incidents if i.end is None and self._follow(i)]
        flagged: set[str] = set()
        for _ in range(10):  # several things can break in the same hour
            best = self._worst(skip=flagged)
            if best is None:
                break
            metric, where, score = best
            flagged.add(metric)
            if metric in self.pending:  # seen two hours in a row: it is real
                incident = Incident(metric, where, self.now, self.now, score=score)
                incident.start = self._since(incident)
                self.incidents.append(incident)
                self._follow(incident)
                news.append(("new", incident))
                flagged.discard(metric)
        self.pending = flagged
        return news

    def _worst(self, skip: set[str]) -> tuple[str, Slice, float] | None:
        best = None
        for window in SET["windows"]:
            hours = self.now - window, self.now
            totals, least = self.totals(*hours), self.least(*hours)
            for metric in METRICS:
                if metric in skip:
                    continue
                score = self.scan(metric, totals, least)
                spot = np.unravel_index(score.argmax(), score.shape)
                if score[spot] >= SET["min_score"] and (best is None or score[spot] > best[2]):
                    best = metric, tuple(int(i) for i in spot), float(score[spot])
        return best

    def _split(self, incident: Incident, start: int, end: int) -> tuple[np.ndarray, np.ndarray]:
        """Got and usual for each hour, inside this incident's slice."""
        cells = (slice(None), slice(None), *self.cells(incident.where))
        actual = self.clean(start, end, incident)[cells]
        got, usual = compare(incident.metric, actual, self.cube.expected[:, start:end][cells])
        return got.sum((1, 2, 3)), usual.sum((1, 2, 3))

    def _since(self, incident: Incident) -> int:
        """When did it begin? The starting hour that makes the whole stretch most surprising."""
        early = max(self.now - 48, self.first - 48)
        got, usual = self._split(incident, early, self.now)
        tail = surprise(got[::-1].cumsum(), usual[::-1].cumsum())[::-1]
        return early + int(tail.argmax())

    def _nested(self, where: Slice) -> np.ndarray:
        """Which slices contain this one, or sit inside it."""
        wider, narrower = np.True_, np.True_
        for axis, (at, everything) in enumerate(zip(where, self.all, strict=True)):
            spots = np.arange(everything + 1)
            shape = [-1 if i == axis else 1 for i in range(len(where))]
            wider = wider & ((spots == at) | (spots == everything)).reshape(shape)
            narrower = narrower & ((spots == at) | (at == everything)).reshape(shape)
        return wider | narrower

    def _follow(self, incident: Incident) -> bool:
        """Sharpens an open incident with the newest hour. Returns True when it is over."""
        if self.now - incident.found <= 24:  # early on there is little data, so look again
            totals = self.totals(incident.start, self.now, but=incident)
            score = self.scan(incident.metric, totals, SET["min_effect"])
            score = np.where(self._nested(incident.where), score, 0)
            if score.max() > 0:
                spot = np.unravel_index(score.argmax(), score.shape)
                incident.where = tuple(int(i) for i in spot)
                incident.score = float(score.max())
                incident.start = self._since(incident)
        got, usual = self._split(incident, incident.start, self.now)
        incident.effect = float(got.sum() / max(usual.sum(), 1e-9) - 1)
        # Over when recent hours look normal. At night there are few orders, so reach further back.
        recent = 6
        while recent < 24 and usual[-recent:].sum() < 30:
            recent += 1
        if len(got) <= recent:
            return False
        latest = got[-recent:].sum() / max(usual[-recent:].sum(), 1e-9) - 1
        if latest / incident.effect > 0.35:
            return False
        length = int(surprise(got.cumsum(), usual.cumsum()).argmax()) + 1
        incident.end = incident.start + length
        incident.effect = float(got[:length].sum() / max(usual[:length].sum(), 1e-9) - 1)
        return True


def watch(
    start: datetime, end: datetime, say: Callable[[Cube, int, Incident, str], None] | None = None
) -> Monitor:
    """Runs hour by hour from start to end, and calls `say` when an incident is new or over."""
    monitor = Monitor(Cube(), start)
    while monitor.now < min(monitor.cube.index(end), monitor.cube.hours):
        for what, incident in monitor.tick():
            incident.id = incident.id or f"I-{len([i for i in monitor.incidents if i.id]) + 1}"
            if say:
                say(monitor.cube, monitor.now, incident, what)
    return monitor
