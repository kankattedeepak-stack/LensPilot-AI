"""Run all local gates. Each run gets a separate folder to preserve failure evidence."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import shutil
import sys

BASE = Path(__file__).resolve().parent


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    destination = BASE / "results" / "runs" / stamp
    destination.mkdir(parents=True)
    print(f"Reports at {destination}", flush=True)
    suites = {
        "tests.txt": ["-m", "unittest", "discover", "-v"],
        "edge_cases.json": ["edge_cases.py", "--json"],
        "judge_cases.json": ["judge_cases.py"],
        "challenges.json": ["replay_challenge.py"],
        "guard.json": ["-m", "eyewear.guard"],
        "evaluation.json": ["evaluate.py"],
        "csv_catalog.json": ["benchmark.py", "--csv", "examples/demo_catalog.csv"],
        "recovery_i1.json": ["eval_iteration1.py"],
        "scale_i1.json": ["check_catalog_scale.py"],
        "scale.json": ["benchmark.py"],
        "flow.json": ["flow_benchmark.py"],
        "economics.json": ["economics.py", "--benchmark", str(destination / "scale.json")],
    }
    failed = []
    for name, argv in suites.items():
        file = destination / name
        with file.open("wb") as out:
            proc = subprocess.run([sys.executable, "-X", "utf8", *argv], cwd=BASE, stdout=out,
                                  stderr=out if name.endswith(".txt") else None, check=False)
        ok = proc.returncode == 0
        if ok and name.endswith(".json"):
            record = json.loads(file.read_text(encoding="utf-8"))
            if name == "guard.json":
                screen = record["classifier_and_rules"]
                # Regression thresholds on the bundled development prompts only.
                ok = screen["true_positive"] >= 18 and screen["false_positive"] <= 1
            if "violating_carts" in record:
                ok = (record["violating_carts"] == 0 and record["correct_carts"] > 0
                      and record["accuracy_pct"] == 100)
            if name == "edge_cases.json":
                ok = (ok and len(record["groups"]) == 8 and record["overall"]["cases"] >= 100
                      and record["correct_carts"] == record["expected_carts"]
                      and min(record[k] for k in ("held_singles", "held_bundles", "correct_blocks",
                                                    "correct_clarifications")) > 0)
        if not ok:
            failed.append(name)
        print(f"{'PASS' if ok else 'FAIL'}  {name}", flush=True)
    node = shutil.which("node")
    if node:
        js = sorted(str(p) for p in (BASE / "tests").glob("*.test.cjs"))
        with (destination / "voice-tests.txt").open("wb") as out:
            check = subprocess.run([node, "--test", *js], cwd=BASE, stdout=out, stderr=out, check=False)
        if check.returncode:
            failed.append("voice-tests.txt")
        print(f"{'PASS' if not check.returncode else 'FAIL'}  voice-tests.txt", flush=True)
    else:
        print("SKIP  JavaScript voice tests (optional Node.js runner unavailable)")
    print("Investigate before demo" if failed else "Local rehearsal passed. Live judge results still required.")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
