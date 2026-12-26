"""The page you read when you are back. One HTML file, no server."""

import json
from datetime import datetime
from html import escape
from pathlib import Path

from app.config import DATA, ROOT
from app.cube import METRICS
from app.results import CAUSES, Results, changes, company

PAGE = DATA / "brief.html"


def money(amount: float) -> str:
    sign = "+" if amount > 0 else "-" if amount < 0 else ""
    amount = abs(amount)
    return f"{sign}${amount / 1000:,.0f}k" if amount >= 1000 else f"{sign}${amount:,.0f}"


def number(metric: str, amount: float) -> str:
    rule = METRICS.get(metric, {})
    if rule.get("size"):
        return f"${amount:,.0f}"
    return f"{amount:.1%}" if "per" in rule else f"{amount:,.0f}"


def when(text: str | None) -> str:
    return datetime.fromisoformat(text).strftime("%a %d %b, %H:%M") if text else "now"


def chart(points: list[tuple[float, float]], run: Results, incident: dict) -> str:
    wide, high = 640, 120
    top = max(max(p) for p in points) * 1.05 or 1
    span = run.end - run.start

    def line(which: int) -> str:
        step = wide / max(len(points) - 1, 1)
        return " ".join(
            f"{i * step:.1f},{high - p[which] / top * high:.1f}" for i, p in enumerate(points)
        )

    start = (datetime.fromisoformat(incident["start"]) - run.start) / span * wide
    end = datetime.fromisoformat(incident["end"]) if incident["end"] else run.end
    end = (end - run.start) / span * wide
    label = f"{METRICS[incident['metric']]['label']} against expected, over the whole holiday"
    return (
        f'<svg viewBox="0 0 {wide} {high}" role="img" aria-label="{escape(label)}">'
        f'<rect x="{start:.1f}" width="{max(end - start, 2):.1f}" height="{high}" class="zone"/>'
        f'<polyline points="{line(1)}" class="usual"/>'
        f'<polyline points="{line(0)}" class="got"/></svg>'
    )


def card(run: Results, incident: dict, cause: dict, log: dict) -> str:
    proof = run.evidence(incident["id"])
    metric, where = incident["metric"], incident["where"]
    row = proof["all_metrics_in_this_slice"][metric]
    impact = proof["money_vs_expected_usd"]
    place = " · ".join(where.values()) or "Whole store"
    change = log.get(cause["change_id"])
    source = (
        f"<b>{escape(change['id'])}</b> {escape(change['team'])}, {when(change['time'])}: "
        f"“{escape(change['note'])}”"
        if change
        else "Nothing in the change log explains it."
    )
    still = '<span class="tag open">still going on</span>' if not incident["end"] else ""
    tone = "good" if impact > 0 else "bad"
    return f"""<article>
<header><div><h2>{escape(cause["headline"])}</h2>
<p class="meta"><span class="tag">{escape(cause["kind"])}</span>{still} {escape(place)} ·
{when(incident["start"])} to {when(incident["end"])}</p></div>
<strong class="{tone}">{money(impact)}</strong></header>
{chart(run.series(metric, where), run, incident)}
<p class="key">{METRICS[metric]["label"]}: <b>{number(metric, row["actual"])}</b>, expected
{number(metric, row["expected"])}. Dashed line: expected.</p>
<p>{escape(cause["why"])}</p>
<p class="do"><b>Do:</b> {escape(cause["action"])}</p>
<p class="source">{source} Confidence: {escape(cause["confidence"])}. Found
{when(incident["found"])}.</p></article>"""


def ordered(run: Results) -> list[dict]:
    """Still going on first, then by money."""

    def rank(incident: dict) -> tuple:
        impact = run.impact(incident["where"], incident["start"], incident["end"] or run.end)
        return incident["end"] is not None, -abs(impact)

    return sorted(run.incidents, key=rank)


def write() -> Path:
    run = Results()
    result = json.loads(CAUSES.read_text(encoding="utf-8"))
    causes = {c["id"]: c for c in result["causes"]}
    log = {c["id"]: c for c in changes(datetime.min, datetime.max)}
    cards = "\n".join(card(run, i, causes[i["id"]], log) for i in ordered(run))
    sales = run.measure("revenue", {}, run.start, run.end)
    rows = []
    for event in run.events:
        day = datetime.fromisoformat(event["day"])
        row = run.measure("orders", {}, day, day.replace(hour=23, minute=59))
        rows.append(
            f"<li><b>{escape(event['name'])}</b>: {row['actual']:,.0f} orders. "
            f"Expected {row['expected']:,.0f}, going by last year.</li>"
        )
    calm = (
        f"<section><h3>Looks odd, but is normal</h3><ul>{''.join(rows)}</ul></section>"
        if rows
        else ""
    )
    going = sum(i["end"] is None for i in run.incidents)
    values = {
        "company": escape(company()),
        "period": f"{run.start:%d %b} to {run.end:%d %b %Y}",
        "count": str(len(run.incidents)),
        "going": str(going),
        "sales": f"${sales['actual'] / 1e6:,.2f}M",
        "change": f"{sales['change_%']:+.1f}%",
        "cards": cards or "<p>Nothing unusual happened.</p>",
        "calm": calm,
        "by": escape(result["by"]),
    }
    page = (ROOT / "app" / "brief.html").read_text(encoding="utf-8")
    for name, value in values.items():
        page = page.replace("{{" + name + "}}", value)
    PAGE.write_text(page, encoding="utf-8")
    return PAGE
