"""Immutable business contract, synthetic evidence, restricted patch interpreter.

The acceptance oracle is a separate settlement ledger; never inferred from patches.
All monetary computations use integer minor units and Decimal HALF_UP rounding.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from pydantic import BaseModel, ConfigDict

CONTRACT = {
    "id": "commerce-v1", "currency": "USD", "currency_exponent": 2,
    "commission_bps": 750, "rounding": "ROUND_HALF_UP",
    "identity": "transaction_id", "deduplication": "identical retries only",
    "refunds": "preserve signed amounts", "evidence_required": True,
    "scope": "Synthetic USD commerce batches; no FX conversion or universal correctness claim.",
}
NODES = [
    {"id": "vendor", "name": "Vendor feed", "kind": "Source", "table": "raw_events"},
    {"id": "transactions", "name": "Transactions", "kind": "Transform", "table": "transactions"},
    {"id": "revenue", "name": "Revenue", "kind": "Aggregate", "table": "revenue"},
    {"id": "commissions", "name": "Commissions", "kind": "Business logic", "table": "commissions"},
    {"id": "dashboard", "name": "Dashboard", "kind": "Published view", "table": "dashboard"},
]
EDGES = [("vendor", "transactions"), ("transactions", "revenue"),
         ("transactions", "commissions"), ("revenue", "dashboard"), ("commissions", "dashboard")]
SCENARIOS = {
    "unit_drift": {"name": "The 100× revenue spike", "label": "Unit drift", "severity": "critical",
                   "description": "Vendor v2 sends cents. Legacy retries still carry dollars. The schema stays valid; the meaning changes."},
    "schema_drift": {"name": "A field disappeared", "label": "Schema drift", "severity": "high",
                     "description": "amount becomes gross_amount. A zero-default patch runs successfully but silently erases revenue."},
    "ambiguous": {"name": "The missing contract", "label": "Ambiguous change", "severity": "high",
                  "description": "An unversioned vendor feed changes values without a unit declaration. Recovery requires human evidence."},
}


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["amount", "gross_amount", "coalesce"]
    unit: Literal["major", "minor", "versioned"]
    missing: Literal["reject", "zero"] = "reject"
    dedupe: Literal["identical"] = "identical"


def commission(cents: int) -> int:
    return int((Decimal(cents) * Decimal(750) / 10000).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def lineage(start="vendor"):
    affected = {start}
    while True:
        expanded = affected | {b for a, b in EDGES if a in affected}
        if expanded == affected:
            break
        affected = expanded
    # Kahn's algorithm; a graph cycle is an error, never an arbitrary recovery order.
    order, todo = [], set(affected)
    while todo:
        ready = sorted(n for n in todo if not any(b == n and a in todo for a, b in EDGES))
        if not ready:
            raise ValueError("Lineage cycle")
        order.extend(ready)
        todo.difference_update(ready)
    return {"nodes": NODES, "edges": [{"source": a, "target": b} for a, b in EDGES],
            "affected": [n["id"] for n in NODES if n["id"] in affected], "recovery_order": order}


def fixture(scenario: str, batch: str) -> dict:
    # Ledger entries are the authoritative synthetic expected outcomes, independent of repair code.
    amounts = [125099, 84950, 4399, 199900, 75000, 2999, 145050, 99800, -1599, 0,
               1, 7, 999999, 50375, 18900, 32999, 41750, 10500, 75099, 250050,
               1299, 48900, 77500, 139999, 62500, 1499, 180075, 82500, 39800, 119900,
               67050, 23000, 95900, 5599, -7500, 100000]
    rows, ledger = [], []
    for i, cents in enumerate(amounts):
        txid = f"{batch}-TX-{i + 1:03d}"
        row = {"transaction_id": txid, "currency": "USD", "merchant": ["Studio North", "Orbit Supply", "Fieldwork"][i % 3],
               "schema_version": "v1" if i in (4, 7, 17, 24, 31) else "v2"}
        major = format(Decimal(cents) / 100, ".2f")
        if scenario == "unit_drift":
            row["amount"] = major if row["schema_version"] == "v1" else str(cents)
        elif scenario == "schema_drift":
            row["gross_amount"] = major
        else:
            row["schema_version"] = "unknown"
            row["amount"] = str(cents)
        rows.append(row)
        # Independent integer reference for the settlement fixture, not the transform's Decimal implementation.
        settled_commission = (1 if cents >= 0 else -1) * ((abs(cents) * 750 + 5000) // 10000)
        ledger.append({"transaction_id": txid, "amount_cents": cents, "commission_cents": settled_commission, "currency": "USD", "merchant": row["merchant"]})
    rows.append(dict(rows[3]))  # Real delivery retry; must not duplicate revenue.
    evidence = [
        {"id": "EV-01", "kind": "contract", "source": "contracts/commerce-v1.json", "trusted": True,
         "content": "Settlement currency USD, two decimal places. Commission 750 bps per transaction, HALF_UP. Refunds retain their sign. Identical delivery retries must be deduplicated."},
        {"id": "EV-02", "kind": "log", "source": f"ingestion/{batch}.log", "trusted": True,
         "content": f"Received {len(rows)} deliveries / {len(ledger)} distinct transaction IDs. Schema versions: {', '.join(sorted({r['schema_version'] for r in rows}))}."},
        {"id": "EV-03", "kind": "code", "source": "transforms/transactions.sql@v1", "trusted": True,
         "content": "SELECT transaction_id, CAST(amount AS DECIMAL(18,2)) * 100 AS amount_cents, currency FROM raw_events;"},
    ]
    if scenario == "unit_drift":
        evidence.append({"id": "EV-04", "kind": "vendor_document", "source": "synthetic-vendor/changelog-v2.md", "trusted": True,
                         "content": "Vendor v2 contract: amount is an integer in USD cents. v1 events, including retries, retain USD dollars. Select the unit by schema_version; never apply a batch-wide conversion."})
    elif scenario == "schema_drift":
        evidence.append({"id": "EV-04", "kind": "vendor_document", "source": "synthetic-vendor/field-migration.md", "trusted": True,
                         "content": "amount was renamed to gross_amount. Values remain USD dollars. Missing amounts must fail; they must never default to zero."})
    else:
        evidence.append({"id": "EV-04", "kind": "vendor_document", "source": "synthetic-vendor/unversioned-feed.md", "trusted": False,
                         "content": "No unit or scale declaration is available for the unversioned feed. Observed magnitudes alone cannot establish the unit."})
    return {"raw": rows, "ledger": ledger, "evidence": evidence, "synthetic": True}


def execute_patch(raw: list[dict], patch: Patch) -> list[dict]:
    result, seen = [], {}
    for row in raw:
        txid = row["transaction_id"]
        if txid in seen:
            if seen[txid] != row:
                raise ValueError(f"Conflicting duplicate transaction: {txid}")
            continue
        seen[txid] = row
        if row["currency"] != CONTRACT["currency"]:
            raise ValueError(f"Unsupported currency: {row['currency']}")
        value = row.get(patch.field) if patch.field != "coalesce" else row.get("gross_amount", row.get("amount"))
        if value is None:
            if patch.missing == "zero":
                value = "0"
            else:
                raise ValueError(f"Missing {patch.field}: {txid}")
        try:
            number = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"Non-numeric amount: {txid}") from exc
        if not number.is_finite() or abs(number) > Decimal("1000000000000"):
            raise ValueError(f"Invalid amount: {txid}")
        unit = patch.unit
        if unit == "versioned":
            unit = {"v1": "major", "v2": "minor"}.get(row["schema_version"])
            if unit is None:
                raise ValueError(f"Unknown schema version: {txid}")
        minor = number * 100 if unit == "major" else number
        if minor != minor.to_integral_value():
            raise ValueError(f"Fractional minor units: {txid}")
        cents = int(minor)
        result.append({"transaction_id": txid, "amount_cents": cents, "commission_cents": commission(cents),
                       "currency": row["currency"], "merchant": row["merchant"]})
    return result


def validate_rows(actual: list[dict], expected: list[dict], evidence_sufficient: bool) -> dict:
    actual_map = {r["transaction_id"]: r for r in actual}
    expected_map = {r["transaction_id"]: r for r in expected}
    mismatches = []
    for txid, exp in expected_map.items():
        got = actual_map.get(txid)
        if got != exp:
            mismatches.append({"transaction_id": txid, "expected": exp, "actual": got})
    checks = [
        ("evidence", "Documented unit & field mapping", evidence_sufficient, "Trusted vendor declaration or recorded human attestation is required."),
        ("identity", "Transaction identity & completeness", set(actual_map) == set(expected_map), "Every expected identity is present; no new identities."),
        ("deduplication", "Exactly-once transaction output", len(actual_map) == len(actual), "Delivery retries cannot create duplicate transactions."),
        ("amounts", "Per-transaction monetary meaning", all(actual_map.get(k, {}).get("amount_cents") == v["amount_cents"] for k, v in expected_map.items()), "Amounts match the independent settlement ledger, including refunds and one-cent boundaries."),
        ("currency", "Currency & merchant attribution", all(actual_map.get(k, {}).get("currency") == v["currency"] and actual_map.get(k, {}).get("merchant") == v["merchant"] for k, v in expected_map.items()), "No currency substitution or merchant reassignment."),
        ("commissions", "Commission & rounding contract", all(actual_map.get(k, {}).get("commission_cents") == v["commission_cents"] for k, v in expected_map.items()), "750 bps per transaction with HALF_UP rounding."),
        ("reconciliation", "Revenue & commission reconciliation", sum(r["amount_cents"] for r in actual) == sum(r["amount_cents"] for r in expected) and sum(r["commission_cents"] for r in actual) == sum(r["commission_cents"] for r in expected), "Aggregate agreement is necessary, but never sufficient."),
    ]
    return {"passed": all(c[2] for c in checks), "checks": [{"id": k, "name": n, "passed": bool(p), "detail": d} for k, n, p, d in checks],
            "mismatches": mismatches[:8], "mismatch_count": len(mismatches), "checked_transactions": len(expected)}


def evaluate(raw: list[dict], ledger: list[dict], patch: Patch, evidence_sufficient: bool) -> dict:
    try:
        rows = execute_patch(raw, patch)
        return {"execution_succeeded": True, "execution_error": None, "rows": rows,
                **validate_rows(rows, ledger, evidence_sufficient)}
    except (ValueError, KeyError, TypeError) as exc:
        return {"execution_succeeded": False, "execution_error": str(exc), "rows": [],
                **validate_rows([], ledger, evidence_sufficient)}


def patch_sql(patch: Patch) -> str:
    field = "COALESCE(gross_amount, amount)" if patch.field == "coalesce" else patch.field
    if patch.missing == "zero":
        field = f"COALESCE({field}, 0)"
    expression = f"CAST({field} AS DECIMAL(18,2))"
    expression += {"major": " * 100", "minor": "", "versioned": " * CASE schema_version\n    WHEN 'v1' THEN 100 WHEN 'v2' THEN 1\n    ELSE NULL END"}[patch.unit]
    return f"-- Explain-only SQL; execution uses a restricted Decimal interpreter.\nSELECT DISTINCT transaction_id,\n  {expression} AS amount_cents,\n  currency, merchant\nFROM raw_events;"


def summarize(rows: list[dict]) -> dict:
    merchants = Counter()
    for row in rows:
        merchants[row["merchant"]] += row["amount_cents"]
    return {"transactions": len(rows), "revenue_cents": sum(r["amount_cents"] for r in rows),
            "commission_cents": sum(r["commission_cents"] for r in rows), "merchants": dict(merchants)}
