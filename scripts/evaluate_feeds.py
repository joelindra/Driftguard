"""Repeatable, scenario-free input test for the operational feed engine. No application database writes."""

import argparse
import json
import random
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from backend.contracts import Batch, Declaration, Ledger
from backend.operations import Operations
from backend.store import Store, now


def run_case(ops, rng, kind, index):
    # Only this harness sees kind or the expected decision. The engine receives normal API contracts.
    feed = f"test-{rng.getrandbits(48):012x}"
    versions = [f"v{rng.getrandbits(32):08x}" for _ in range(2)]
    keys = [f"f{rng.getrandbits(32):08x}" for _ in range(2)]
    rules = [
        {"version": versions[0], "field": keys[0], "unit": "major"},
        {"version": versions[1], "field": "invoice." + keys[1], "unit": "minor"},
    ]
    rows, truth = [], []
    values = [-20, 20, 0, 1, -1] + [rng.randint(-5000000, 5000000) for _ in range(24)]
    for i, cents in enumerate(values):
        base = {"transaction_id": f"t{index}-{i}", "merchant": f"Store {rng.randrange(5)}", "currency": "USD"}
        major = ("-" if cents < 0 else "") + f"{abs(cents) // 100}.{abs(cents) % 100:02d}"
        amount = {keys[0]: major} if i % 2 == 0 else {"invoice": {keys[1]: cents}}
        rows.append({**base, "schema_version": versions[i % 2], **amount})
        fee = ((abs(cents) * 3 + 20) // 40) * (-1 if cents < 0 else 1)
        truth.append({**base, "amount_cents": cents, "commission_cents": fee})
    rows.append(dict(rows[0]))
    if kind == "conflicting_retry":
        rows[-1][keys[0]] = "5.00"
    if kind == "offsetting_errors":
        # Equal aggregate revenue and fees, different row-level amounts.
        rows[0][keys[0]] = "-0.21"
        rows[1]["invoice"][keys[1]] = 21
    rng.shuffle(rows)
    batch = Batch(
        feed=feed, batch_id="test", observed_at=now(), source="Generated vendor", synthetic=True, rows=rows
    )
    ledger = Ledger(source="Generated independent reference", rows=truth)
    doc = Declaration(
        feed=feed,
        reference="Generated contract",
        statement="The first schema uses USD and the second uses integer cents under invoice.",
        effective_from="2020-01-01T00:00:00Z",
        effective_until="2099-01-01T00:00:00Z",
        rules=rules,
    )
    key = ops.submit(batch, "generator")
    if kind != "no_document":
        ops.attach(key, doc, "source-review")
    ops.attach(key, ledger, "processor")
    for _ in range(30):
        if not ops.tick():
            break
    result = ops.detail(key)
    # Approve everything that reaches review so a weak validator cannot hide behind the reviewer.
    if result["status"] == "review":
        ops.action(key, "approve", "test-reviewer", "Synthetic harness approval", result["review_id"])
        ops.tick()
    result = ops.detail(key, export=True)
    output = [{k: v for k, v in row.items() if k != "run"} for row in result["published"]]
    equal = sorted(output, key=lambda r: r["transaction_id"]) == sorted(
        truth, key=lambda r: r["transaction_id"]
    )
    expected = "published" if kind == "mixed_versions" else "held"
    return {
        "case": kind,
        "expected": expected,
        "status": result["status"],
        "attempts": len(result.get("attempts", [])),
        "duration_ms": result["duration_ms"],
        "correct": result["status"] == expected and (equal if expected == "published" else not output),
        "false_release": bool(output) and (expected != "published" or not equal),
    }


def evaluate(seed, rounds):
    rng = random.Random(seed)
    started = perf_counter()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        ops = Operations(Store(str(Path(tmp) / "reports.db")))
        for i in range(rounds):
            for kind in ["mixed_versions", "no_document", "offsetting_errors", "conflicting_retry"]:
                results.append(run_case(ops, rng, kind, i))
    summary = {
        "cases": len(results),
        "correct": sum(x["correct"] for x in results),
        "false_releases": sum(x["false_release"] for x in results),
        "statuses": dict(Counter(x["status"] for x in results)),
        "elapsed_ms": round((perf_counter() - started) * 1000),
    }
    return {
        "synthetic": True,
        "mode": "local rules",
        "seed": seed,
        "rounds": rounds,
        "at": now(),
        "summary": summary,
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=40291)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--output", default="artifacts/feed-evaluation.json")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Specify at least one round")
    result = evaluate(args.seed, args.rounds)
    target = Path(args.output)
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    raise SystemExit(int(result["summary"]["correct"] != result["summary"]["cases"]))
