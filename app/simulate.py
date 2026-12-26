"""Makes the fake store: 14 months of hourly numbers, with the incidents in evals/planted.yaml.

Only this file and the eval read the answer key.
"""

from datetime import datetime, timedelta

import numpy as np
import yaml

from app.config import AWAY_TO, CONFIG, DATA, DB, PLANTED, connect

START = datetime(2025, 10, 20)
REGIONS = {"Northeast": 0.24, "South": 0.34, "Midwest": 0.2, "West": 0.22}
PRODUCTS = {  # share of visits, conversion, price
    "Headphones": (0.17, 0.045, 120),
    "Laptops": (0.12, 0.02, 850),
    "Kitchen": (0.2, 0.045, 60),
    "Toys": (0.2, 0.06, 35),
    "Fitness": (0.14, 0.035, 80),
    "Beauty": (0.17, 0.055, 30),
}
CHANNELS = {  # share of visits, how well it converts compared with the average
    "App": (0.25, 1.3),
    "Organic": (0.28, 1.0),
    "Paid search": (0.2, 1.1),
    "Paid social": (0.17, 0.6),
    "Email": (0.1, 1.2),
}
EVENTS = {  # visits, conversion
    "Black Friday weekend": (1.9, 1.35),
    "Cyber Monday": (2.1, 1.4),
    "Thanksgiving": (0.8, 1.1),
    "Christmas Eve": (0.65, 0.8),
    "Christmas Day": (0.45, 0.7),
}
VISITS_PER_DAY = 260_000
DAY_SHAPE = 0.25 + np.exp(-(((np.arange(24) - 14.5) / 5.5) ** 2))
WEEK_SHAPE = np.array([1.02, 0.98, 0.97, 0.98, 1.0, 1.05, 1.1])


def as_time(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def build(seed: int = 7) -> None:
    rng = np.random.default_rng(seed)
    hours = int((AWAY_TO - START).total_seconds() // 3600)
    times = [START + timedelta(hours=h) for h in range(hours)]
    names = [list(REGIONS), list(PRODUCTS), list(CHANNELS)]
    shape = (hours, *(len(n) for n in names))

    level = DAY_SHAPE[[t.hour for t in times]] / DAY_SHAPE.sum()
    level = level * WEEK_SHAPE[[t.weekday() for t in times]] * VISITS_PER_DAY
    event_conversion = np.ones(hours)
    for name, dates in CONFIG["events"].items():
        for day in dates:
            hit = np.array([t.date() == day for t in times])
            wobble = rng.normal(1, 0.03)  # no two Christmases are the same
            level[hit] *= EVENTS[name][0] * wobble
            event_conversion[hit] = EVENTS[name][1]

    share = np.array(list(REGIONS.values()))[:, None, None]
    share = share * np.array([p[0] for p in PRODUCTS.values()])[:, None]
    share = share * np.array([c[0] for c in CHANNELS.values()])
    visits = level[:, None, None, None] * share
    # Whole days run a little hot or cold, and so does every hour.
    days = np.repeat(rng.normal(1, 0.02, hours // 24 + 1), 24)[:hours]
    visits = visits * (days * rng.normal(1, 0.03, hours))[:, None, None, None]
    conversion = np.array([p[1] for p in PRODUCTS.values()])[:, None]
    conversion = conversion * np.array([c[1] for c in CHANNELS.values()])
    conversion = event_conversion[:, None, None, None] * np.broadcast_to(conversion, shape)
    price = np.broadcast_to(np.array([p[2] for p in PRODUCTS.values()])[:, None], shape)

    planted = yaml.safe_load(PLANTED.read_text(encoding="utf-8"))
    levers = {
        "sessions": visits,
        "conversion": conversion.copy(),
        "order_value": price.astype(float),
        "failure": np.full(shape, 0.03),
        "refund": np.full(shape, 0.06),
        "recorded_sessions": np.ones(shape),
    }
    for incident in planted["incidents"]:
        start = as_time(incident["start"])
        end = as_time(incident["end"]) if incident["end"] else AWAY_TO
        when = slice(*(int((t - START).total_seconds() // 3600) for t in (start, end)))
        index = [when]
        for dimension, values in zip(CONFIG["dimensions"], names, strict=True):
            chosen = incident["where"].get(dimension)
            index.append(slice(None) if chosen is None else values.index(chosen))
        for lever, factor in incident["multiply"].items():
            levers[lever][tuple(index)] *= factor

    sessions = rng.poisson(levers["sessions"])
    attempts = rng.binomial(sessions, np.minimum(levers["conversion"] / 0.97, 0.9))
    orders = attempts - rng.binomial(attempts, levers["failure"])
    spread = rng.normal(0, 0.35, shape) / np.sqrt(np.maximum(orders, 1))
    revenue = np.round(orders * levers["order_value"] * (1 + spread), 2)
    refunds = rng.binomial(orders, levers["refund"])
    recorded = rng.binomial(sessions, levers["recorded_sessions"])

    grid = np.indices(shape).reshape(4, -1)
    columns = {"hour": np.array(times, dtype="datetime64[us]")[grid[0]]}
    for position, dimension in enumerate(CONFIG["dimensions"]):
        columns[dimension] = grid[position + 1].astype("int8")
    for name, values in [
        ("sessions", recorded),
        ("attempts", attempts),
        ("orders", orders),
        ("revenue", revenue),
        ("refunds", refunds),
    ]:
        columns[name] = values.ravel()

    DATA.mkdir(parents=True, exist_ok=True)
    DB.unlink(missing_ok=True)
    with connect(read_only=False) as db:
        db.register("made", columns)
        picks = ", ".join(
            f"{values!r}[{dimension} + 1] as {dimension}"
            for dimension, values in zip(CONFIG["dimensions"], names, strict=True)
        )
        rest = ", ".join(CONFIG["measures"])
        db.execute(f"create table facts as select hour, {picks}, {rest} from made")
        db.execute("create table change_log (id text, time timestamp, team text, note text)")
        rows = [[c[0], as_time(c[1]), c[2], c[3]] for c in planted["changes"]]
        db.executemany("insert into change_log values (?, ?, ?, ?)", rows)
