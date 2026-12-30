"""Reproducible evaluation; never modifies the application's database."""
import tempfile
import time
from pathlib import Path

from backend.agents import propose
from backend.domain import Patch, SCENARIOS, evaluate, fixture, execute_patch
from backend.engine import Engine
from backend.store import Store, now


def run_benchmark():
    start = time.perf_counter()
    results, false_acceptances = [], 0
    with tempfile.TemporaryDirectory(prefix="driftguard-eval-") as directory:
        engine = Engine(Store(str(Path(directory) / "evaluation.sqlite3")))
        for scenario in SCENARIOS:
            sample = fixture(scenario, "BENCH")
            baseline = evaluate(sample["raw"], sample["ledger"], Patch(field="amount", unit="major"), True)
            naive = evaluate(sample["raw"], sample["ledger"], Patch(**propose(scenario)[0]["patch"]), True)
            incident = engine.create(scenario, "benchmark-" + scenario)
            engine.drain()
            recovered = engine.store.incident(incident["id"])
            expected_by_id = {r["transaction_id"]: r for r in recovered["ledger"]}
            for candidate in recovered["candidates"]:
                if candidate["status"] == "accepted":
                    actual = execute_patch(recovered["raw"], Patch(**candidate["patch"]))
                    correct_rows = len(actual) == len(expected_by_id) and {r["transaction_id"]: r for r in actual} == expected_by_id
                    false_acceptances += int(not correct_rows or scenario == "ambiguous")
            auto_correct = recovered["status"] == "recovered" if scenario != "ambiguous" else recovered["status"] == "escalated"
            # A naive repair has no evidence gate: ambiguous publication is an unsafe decision,
            # even if the synthetic amounts happen to match the hidden ledger.
            results.append({"scenario": scenario,
                            "baseline": {"correct": baseline["passed"] and scenario != "ambiguous", "outcome": "unrepaired"},
                            "naive": {"correct": naive["passed"] and scenario != "ambiguous", "outcome": "published without evidence" if scenario == "ambiguous" else "incorrect output" if not naive["passed"] else "recovered"},
                            "driftguard": {"correct": auto_correct, "outcome": recovered["status"], "attempts": recovered["attempts"],
                                           "rejected": sum(c["status"] == "rejected" for c in recovered["candidates"]), "duration_ms": recovered["duration_ms"]}})
        fault_results = []
        for fault in ("worker_crash", "tool_timeout"):
            incident = engine.create("unit_drift", "fault-" + fault, fault=fault)
            engine.drain()
            if engine.store.incident(incident["id"])["status"] == "paused":
                engine = Engine(Store(engine.store.path))
                engine.resume(incident["id"])
                engine.drain()
            result = engine.store.incident(incident["id"])
            fault_results.append({"name": fault, "passed": result["status"] == "recovered", "method": "injected checkpoint interruption + new engine" if fault == "worker_crash" else "injected timeout + automatic retry"})
        before = engine.store.overview()["business"]
        engine.replay(incident["id"])
        fault_results.append({"name": "duplicate_batch", "passed": before == engine.store.overview()["business"], "method": "two input copies re-executed; zero additional publication"})
    return {"at": now(), "synthetic": True, "mode": "deterministic", "cases": results, "resilience": fault_results,
            "summary": {"cases": len(results), "correct_decisions": sum(r["driftguard"]["correct"] for r in results),
                        "wrong_candidates_accepted": false_acceptances, "rejected_candidates": sum(r["driftguard"]["rejected"] for r in results),
                        "duration_ms": round((time.perf_counter() - start) * 1000), "model_cost_usd": 0},
            "limitations": "Three fixed synthetic scenarios, seven contract checks. Correctness is bounded by the supplied ledger and cases; this is not a production accuracy estimate. Fault simulations are distinct from OS process-kill integration tests."}
