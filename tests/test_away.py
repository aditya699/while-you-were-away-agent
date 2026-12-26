import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from app import brief, cli, investigate, mcp_server
from app.config import AWAY_FROM
from app.detect import surprise, watch
from app.results import ToolError
from evals.run import key, match


def test_every_planted_incident_is_found_and_nothing_else(run):
    for planted in key():
        assert any(match(found, planted) for found in run.incidents), planted["id"]
    assert len(run.incidents) == len(key())


def test_christmas_is_expected(run):
    assert {e["name"] for e in run.events} == {"Christmas Eve", "Christmas Day"}
    christmas = run.measure("sessions", {}, "2026-12-25 00:00", "2026-12-26 00:00")
    before = run.measure("sessions", {}, "2026-12-18 00:00", "2026-12-19 00:00")
    assert christmas["actual"] < before["actual"] * 0.7  # a very quiet day...
    assert abs(christmas["change_%"]) < 15  # ...that surprises nobody


def test_the_monitor_never_looks_ahead(run):
    """Stopping early gives the same alerts, at the same hours, as the full run."""
    early = watch(AWAY_FROM, AWAY_FROM + timedelta(days=5))
    found = [str(early.cube.time(i.found)) for i in early.incidents]
    limit = str(AWAY_FROM + timedelta(days=5))
    assert found == [i["found"] for i in run.incidents if i["found"] <= limit]


def test_surprise_is_zero_when_nothing_changed_and_grows_with_size():
    got = surprise(np.array([100.0, 150.0, 1500.0, 50.0]), np.array([100.0, 100.0, 1000.0, 100.0]))
    assert got[0] == 0
    assert 0 < got[1] < got[2]
    assert got[3] > 0


def test_broken_tracking_looks_different_from_lost_customers(run):
    tracking = next(i for i in run.incidents if i["where"] == {"region": "Midwest"})
    moved = run.evidence(tracking["id"])["all_metrics_in_this_slice"]
    assert moved["sessions"]["change_%"] < -50
    assert abs(moved["orders"]["change_%"]) < 10


def test_tools_answer_and_explain_mistakes(run):
    pack = json.loads(mcp_server.incidents())
    assert len(pack["incidents"]) == len(run.incidents)
    times = {"start": "2026-12-16 09:00", "end": "2026-12-18 12:00"}
    split = json.loads(mcp_server.drill("conversion", "region", **times))
    assert min(split, key=lambda r: split[r]["change_%"]) == "West"
    log = json.loads(mcp_server.change_log("2026-12-14 00:00", "2026-12-15 00:00"))
    assert "C-103" in {c["id"] for c in log}
    with pytest.raises(ToolError, match="There are: Midwest"):
        mcp_server.drill("sessions", "product", **times, where={"region": "Mars"})
    with pytest.raises(ToolError, match="No metric"):
        mcp_server.drill("profit", "region", **times)
    with pytest.raises(ToolError, match="Write times like"):
        mcp_server.change_log("yesterday", "today")


def test_the_agents_view_does_not_contain_the_answers(run):
    for planted in key():
        assert f'"{planted["id"]}"' not in mcp_server.incidents()


def test_a_bad_reply_from_the_model_is_caught(run):
    first = run.incidents[0]["id"]
    row = {"id": first, "headline": "x", "kind": "aliens", "change_id": "C-116", "why": "y"}
    causes = investigate.check(json.dumps([row]), run)
    assert [c["id"] for c in causes] == [i["id"] for i in run.incidents]
    assert causes[0]["kind"] == "unknown"
    assert causes[0]["change_id"] is None  # C-116 happened ten days later
    assert causes[1]["headline"] == "Not explained"
    assert investigate.check("sorry, no", run)[0]["kind"] == "unknown"


def test_the_brief_escapes_text_and_puts_open_incidents_first(run):
    result = investigate.by_rules()
    result["causes"][0]["why"] = "<script>alert(1)</script>"
    investigate.save(result)
    page = brief.write().read_text(encoding="utf-8")
    assert "<script>" not in page
    assert "{{" not in page
    assert page.count("<article>") == len(run.incidents)
    assert "still going on" in page.split("</article>")[0]


def test_alert_posts_only_incidents_from_the_newest_hour(run):
    posts = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    assert cli.alert(run, url) == 0  # nothing new in the last hour of the holiday
    run.incidents[0]["found"], kept = str(run.end), run.incidents[0]["found"]
    try:
        assert cli.alert(run, url) == 1
    finally:
        run.incidents[0]["found"] = kept
        server.shutdown()
    assert "Payment failure rate" in posts[0]["text"]
