"""Scores the detector and the investigator against evals/planted.yaml."""

import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

from app import investigate, simulate
from app.config import AWAY_FROM, AWAY_TO, CONFIG, DATA, PLANTED, ROOT
from app.detect import watch

SCORES = ROOT / "evals" / "results.json"
# 7 is the demo. 14 showed that holidays need a wider margin. 21 to 23 were first run after that.
SEEDS = [7, 14, 21, 22, 23]
QUIET = (datetime(2026, 10, 12), datetime(2026, 11, 22))  # nothing was planted here


def key() -> list[dict]:
    return yaml.safe_load(PLANTED.read_text(encoding="utf-8"))["incidents"]


def incidents(start: datetime, end: datetime) -> list[dict]:
    monitor = watch(start, end)
    cube = monitor.cube
    return [
        {
            "metric": i.metric,
            "where": {
                d: v[w]
                for (d, v), w in zip(cube.values.items(), i.where, strict=True)
                if w < len(v)
            },
            "start": str(cube.time(i.start)),
            "found": str(cube.time(i.found)),
        }
        for i in monitor.incidents
    ]


def match(found: dict, planted: dict) -> bool:
    gap = datetime.fromisoformat(found["start"]) - simulate.as_time(planted["start"])
    same = found["metric"] == planted["metric"] and found["where"] == planted["where"]
    return same and abs(gap.total_seconds()) <= 6 * 3600


def one_seed(seed: int, holidays: bool = True) -> dict:
    """Runs in its own process, with its own data folder."""
    simulate.build(seed)
    if not holidays:
        CONFIG["events"].clear()
    found = incidents(AWAY_FROM, AWAY_TO)
    waits = []
    for planted in key():
        hits = [f for f in found if match(f, planted)]
        if hits:
            wait = datetime.fromisoformat(hits[0]["found"]) - simulate.as_time(planted["start"])
            waits.append(wait.total_seconds() / 3600)
    result = {
        "seed": seed,
        "found": len(waits),
        "planted": len(key()),
        "hours_to_find": waits,
        "extra_alerts": len(found) - len(waits),
    }
    if holidays:
        result["false_alarms_in_41_quiet_days"] = len(incidents(*QUIET))
    return result


def in_process(arguments: list) -> dict:
    with tempfile.TemporaryDirectory(prefix="eval-", ignore_cleanup_errors=True) as folder:
        call = f"save(one_seed(*{arguments}))"
        code = f"from evals.run import one_seed, save; {call}"
        env = {**os.environ, "DATA_DIR": folder}
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env)
        if done.returncode:
            raise RuntimeError(f"The detector run for {arguments} failed, see above")
        return json.loads((Path(folder) / "score.json").read_text(encoding="utf-8"))


def save(score: dict) -> None:
    (DATA / "score.json").write_text(json.dumps(score), encoding="utf-8")


def score_causes(causes: list[dict], run: list[dict]) -> dict:
    change = kind = 0
    wrong = []
    for planted in key():
        for incident, cause in zip(run, causes, strict=True):
            if match(incident, planted):
                change += cause["change_id"] == planted["change"]
                kind += cause["kind"] == planted["kind"]
                if (cause["change_id"], cause["kind"]) != (planted["change"], planted["kind"]):
                    wrong.append(f"{planted['id']}: {cause['change_id']}, {cause['kind']}")
    return {"right_change": change, "right_kind": kind, "of": len(key()), "wrong": wrong}


def main(model: str | None, repeats: int) -> None:
    from app.results import Results

    print("Detector: five different stores, then one without the holiday list...")
    jobs = [[seed, True] for seed in SEEDS] + [[SEEDS[0], False]]
    with ThreadPoolExecutor(3) as pool:
        *seeds, blind = pool.map(in_process, jobs)
    for row in seeds:
        print(
            f"  seed {row['seed']}: {row['found']}/{row['planted']} found, "
            f"{row['extra_alerts']} extra alerts, "
            f"{row['false_alarms_in_41_quiet_days']} false alarms in 41 quiet days"
        )
    print(f"  without the holiday list: {blind['extra_alerts']} extra alerts")
    waits = sorted(w for row in seeds for w in row["hours_to_find"])
    print(f"  hours to find: median {waits[len(waits) // 2]:.0f}, slowest {waits[-1]:.0f}")
    scores = json.loads(SCORES.read_text(encoding="utf-8")) if SCORES.exists() else {}
    scores["detector"] = {"seeds": seeds, "without_holiday_list": blind}

    run = Results().incidents
    scores.setdefault("causes", {})["rules"] = [score_causes(investigate.by_rules()["causes"], run)]
    if model:
        scores["causes"][model] = []
        for _ in range(repeats):
            result = investigate.by_claude(model)
            row = score_causes(result["causes"], run)
            scores["causes"][model].append({**row, "cost_usd": round(result["cost_usd"], 3)})
    for name, rows in scores["causes"].items():
        for row in rows:
            print(
                f"Causes, {name}: change {row['right_change']}/{row['of']}, "
                f"kind {row['right_kind']}/{row['of']} {row['wrong']}"
            )
    SCORES.write_text(json.dumps(scores, indent=1) + "\n", encoding="utf-8")
