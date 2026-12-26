"""One fake store and one full run, shared by all the tests. Uses its own data folder."""

import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="away-test-")

import pytest

from app import results, simulate
from app.config import AWAY_FROM, AWAY_TO
from app.detect import watch


@pytest.fixture(scope="session")
def run() -> results.Results:
    simulate.build()
    return results.save(watch(AWAY_FROM, AWAY_TO))
