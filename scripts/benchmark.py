"""Run with: python -m scripts.benchmark --output artifacts/benchmark.json"""
import argparse
import json
from pathlib import Path

from backend.benchmark import run_benchmark

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="artifacts/benchmark.json")
    args = parser.parse_args()
    result = run_benchmark()
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    print(f"Report: {target.resolve()}")
    raise SystemExit(0 if result["summary"]["correct_decisions"] == result["summary"]["cases"] and all(r["passed"] for r in result["resilience"]) else 1)
