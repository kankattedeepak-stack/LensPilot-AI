"""On-demand, isolated rehearsal. Never alter storefront inventory or pass session inputs to tests."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from time import perf_counter

from .store import Store, StoreError

_LOCK = threading.Lock()
SCALE = Path(__file__).resolve().parents[1] / "results" / "scale.json"


class SandboxBuyer:
    def __init__(self, store):
        self.store, self.key = store, None

    def call(self, method, endpoint, data=None, expected=200):
        try:
            self.key, result = self.store.request(self.key, method, "/api/" + endpoint, data)
        except StoreError as error:
            if expected == error.status:
                return {}
            raise
        if expected != 200:
            raise AssertionError("Expected block missing")
        return result


def rehearse():
    from judge_cases import CASES, run_case, summarize
    if not _LOCK.acquire(blocking=False):
        raise StoreError(429, "A rehearsal is in progress. Try again shortly.")
    try:
        sandbox = Store(clock=lambda: 0.0)
        try:
            rows = []
            for case in CASES:
                row = {"name": case.name, "expected": case.outcome, "passed": False}
                started = perf_counter()
                try:
                    run_case(sandbox, case, row, client=SandboxBuyer)
                    row["passed"] = True
                except Exception as error:
                    row["error"] = type(error).__name__
                row["scenario_ms"] = round((perf_counter() - started) * 1000, 3)
                rows.append(row)
            return summarize(rows, "Staged service calls")
        finally:
            sandbox.close()
    finally:
        _LOCK.release()


def scenarios(data):
    from economics import project
    return project(json.loads(SCALE.read_text(encoding="utf-8")), **data)

_EDGE_LOCK = threading.Lock()


def run_edges():
    """The web caller supplies no arguments. Always run all fixed cases on a private inventory."""
    from edge_cases import run
    if not _EDGE_LOCK.acquire(blocking=False):
        raise StoreError(429, "Edge cases are running. Try again shortly.")
    try:
        return run()
    finally:
        _EDGE_LOCK.release()
