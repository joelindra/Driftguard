from copy import deepcopy

import pytest
from pydantic import ValidationError

from backend.agents import propose
from backend.domain import Patch, commission, evaluate, execute_patch, fixture, lineage, validate_rows


@pytest.mark.parametrize("scenario", ["unit_drift", "schema_drift"])
def test_wrong_patch_executes_but_business_checks_reject(scenario):
    sample = fixture(scenario, "TEST")
    bad, good = propose(scenario)
    rejected = evaluate(sample["raw"], sample["ledger"], Patch(**bad["patch"]), True)
    assert rejected["execution_succeeded"] is True
    assert rejected["passed"] is False
    assert rejected["mismatch_count"] > 0
    accepted = evaluate(sample["raw"], sample["ledger"], Patch(**good["patch"]), True)
    assert accepted["passed"] is True
    assert len(accepted["rows"]) == 36


def test_aggregate_cancellation_does_not_hide_row_errors():
    expected = fixture("unit_drift", "TEST")["ledger"]
    altered = deepcopy(expected)
    altered[0]["amount_cents"] += 10000
    altered[1]["amount_cents"] -= 10000
    result = validate_rows(altered, expected, True)
    checks = {c["id"]: c["passed"] for c in result["checks"]}
    assert checks["reconciliation"] is True
    assert checks["amounts"] is False
    assert result["passed"] is False


@pytest.mark.parametrize(("cents", "expected"), [(0, 0), (1, 0), (7, 1), (20, 2), (-20, -2), (125099, 9382), (-1599, -120)])
def test_independent_commission_boundaries(cents, expected):
    assert commission(cents) == expected


def test_ambiguous_even_exact_numbers_require_evidence():
    sample = fixture("ambiguous", "TEST")
    result = evaluate(sample["raw"], sample["ledger"], Patch(field="amount", unit="minor"), False)
    assert result["mismatch_count"] == 0
    assert not result["passed"]
    assert [c["id"] for c in result["checks"] if not c["passed"]] == ["evidence"]


def test_duplicates_are_deduped_but_conflicting_retries_fail():
    sample = fixture("unit_drift", "TEST")
    patch = Patch(field="amount", unit="versioned")
    assert len(execute_patch(sample["raw"] * 3, patch)) == 36
    conflict = dict(sample["raw"][0], amount="50")
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        execute_patch(sample["raw"] + [conflict], patch)


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity", "not money", "0.001", "9999999999999999999999999999999"])
def test_nonfinite_fractional_or_invalid_money_rejected(amount):
    row = fixture("unit_drift", "TEST")["raw"][0]
    row["amount"] = amount
    with pytest.raises(ValueError):
        execute_patch([row], Patch(field="amount", unit="minor"))


def test_unknown_currency_or_version_rejected():
    row = fixture("unit_drift", "TEST")["raw"][0]
    with pytest.raises(ValueError, match="Unsupported currency"):
        execute_patch([dict(row, currency="EUR")], Patch(field="amount", unit="minor"))
    with pytest.raises(ValueError, match="Unknown schema version"):
        execute_patch([dict(row, schema_version="v3")], Patch(field="amount", unit="versioned"))


def test_patch_cannot_execute_code_or_rewrite_contract():
    with pytest.raises(ValidationError):
        Patch(field="amount; DROP TABLE transactions", unit="major")
    with pytest.raises(ValidationError):
        Patch(field="amount", unit="major", commission_bps=0)
    with pytest.raises(ValidationError):
        Patch(field="amount", unit="major", sql="DELETE FROM settings")


def test_identity_extra_duplicate_and_currency_invariants():
    expected = fixture("unit_drift", "TEST")["ledger"]
    for altered in [expected[:-1], expected + [expected[0]], [dict(expected[0], transaction_id="extra")] + expected[1:], [dict(expected[0], currency="EUR")] + expected[1:]]:
        assert not validate_rows(altered, expected, True)["passed"]


def test_lineage_topology_and_blast_radius():
    graph = lineage()
    order = graph["recovery_order"]
    assert len(order) == len(set(order)) == 5
    for edge in graph["edges"]:
        assert order.index(edge["source"]) < order.index(edge["target"])
    assert set(lineage("commissions")["affected"]) == {"commissions", "dashboard"}
