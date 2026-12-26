"""Paths, settings and the holiday."""

import os
from datetime import datetime
from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("DATA_DIR") or ROOT / "data")
DB = DATA / "store.duckdb"
CONFIG = yaml.safe_load((ROOT / "app" / "config.yaml").read_text(encoding="utf-8"))
PLANTED = ROOT / "evals" / "planted.yaml"

# You left on Friday evening, 11 December, and came back on Saturday, 26 December 2026.
AWAY_FROM = datetime(2026, 12, 12)
AWAY_TO = datetime(2026, 12, 26)


def connect(read_only: bool = True) -> duckdb.DuckDBPyConnection:
    """The progress bar is off because it prints to stdout, where the MCP server talks."""
    db = duckdb.connect(str(DB), read_only=read_only)
    db.execute("set enable_progress_bar = false")
    return db
