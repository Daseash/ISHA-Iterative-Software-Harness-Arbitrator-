"""Pytest isolation: unit tests must never write into the audited results/ tree.

`results/` holds the Docker evidence behind every published number. Test runs used
to append synthetic rows to results/attempts.jsonl and results/apply_failures/,
which corrupted the audited scoreboard. Redirect those writers to a temp dir.
"""

import os

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_results_dir(tmp_path_factory):
    prev = os.environ.get("ISHA_RESULTS_DIR")
    os.environ["ISHA_RESULTS_DIR"] = str(tmp_path_factory.mktemp("isha_results"))
    yield
    if prev is None:
        os.environ.pop("ISHA_RESULTS_DIR", None)
    else:
        os.environ["ISHA_RESULTS_DIR"] = prev
