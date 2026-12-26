"""python -m app.cli demo | simulate | run | explain | eval"""

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime

from app import brief, investigate, results, simulate
from app.config import AWAY_FROM, AWAY_TO, DB
from app.cube import METRICS, Cube
from app.detect import Incident, watch
from app.results import Results


def describe(incident: dict, run: Results) -> str:
    end = incident["end"] or run.end
    row = run.measure(incident["metric"], incident["where"], incident["start"], end)
    place = " x ".join(incident["where"].values()) or "whole store"
    return f"{METRICS[incident['metric']]['label']} {row['change_%']:+.0f}% in {place}"


def run(start: datetime, end: datetime, pause: float = 0) -> Results:
    print(f"Watching {start} to {end}, one hour at a time...")

    def say(cube: Cube, now: int, incident: Incident, what: str) -> None:
        parts = zip(cube.values.values(), incident.where, strict=True)
        place = " x ".join(v[w] for v, w in parts if w < len(v)) or "whole store"
        label = METRICS[incident.metric]["label"]
        text = (
            f"{label} {incident.effect:+.0%} in {place}"
            if what == "new"
            else f"normal again since {cube.time(incident.end):%H:%M}"
        )
        print(f"  {cube.time(now):%a %d %b %H:%M}  {incident.id}  {text}", flush=True)
        time.sleep(pause)

    return results.save(watch(start, end, say))


def alert(found: Results, url: str) -> int:
    """Posts incidents found in the newest hour. The body works for Slack and Discord webhooks."""
    fresh = [i for i in found.incidents if i["found"] == str(found.end)]
    for incident in fresh:
        text = f"{incident['id']}: {describe(incident, found)}, since {incident['start']}"
        body = json.dumps({"text": text, "content": text}).encode()
        request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10):
            pass
    return len(fresh)


def explain(model: str) -> None:
    if model == "rules":
        result = investigate.by_rules()
    else:
        print(f"Claude ({model}) is investigating. This takes a minute or two...")
        result = investigate.by_claude(model)
    investigate.save(result)
    page = brief.write()
    print(f"Your brief: {page}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="make the fake store, watch it, write the brief. No AI.")
    commands.add_parser("simulate", help="only make the fake store")
    one = commands.add_parser("run", help="watch a period hour by hour")
    one.add_argument("--from", dest="start", type=datetime.fromisoformat, default=AWAY_FROM)
    one.add_argument("--to", dest="end", type=datetime.fromisoformat, default=AWAY_TO)
    one.add_argument("--alert", action="store_true", help="post new incidents to WEBHOOK_URL")
    two = commands.add_parser("explain", help="find the causes and write the brief")
    two.add_argument("--model", default="haiku", help="a Claude model, or: rules")
    three = commands.add_parser("eval", help="score everything against the answer key")
    three.add_argument("--model", help="also score this Claude model, for example haiku")
    three.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()

    if args.command in ("demo", "simulate"):
        print("Making 14 months of a fake online store...")
        simulate.build()
    elif args.command == "run" and not DB.exists():
        parser.error("no data yet: run `simulate` first, or see docs/guide.md for your own data")
    if args.command == "run" and args.alert and not os.environ.get("WEBHOOK_URL"):
        parser.error("--alert needs WEBHOOK_URL, for example a Slack incoming webhook")
    if args.command == "demo":
        run(AWAY_FROM, AWAY_TO, pause=0.15)
        explain("rules")
    elif args.command == "run":
        found = run(args.start, args.end)
        if args.alert:
            print(f"Alerts sent: {alert(found, os.environ['WEBHOOK_URL'])}")
    elif args.command == "explain":
        explain(args.model)
    elif args.command == "eval":
        from evals.run import main as evaluate

        evaluate(args.model, args.repeats)


if __name__ == "__main__":
    main()
