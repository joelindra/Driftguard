"""Input contracts and the independent acceptance boundary for imported batches."""

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

from backend.domain import Patch, execute_patch, summarize, validate_rows

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
FieldPath = Annotated[
    str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,39}(\.[A-Za-z_][A-Za-z0-9_]{0,39}){0,3}$")
]
Reference = Annotated[str, Field(min_length=4, max_length=200)]
MAX_ROWS = 5000
RESERVED = {"transaction_id", "merchant", "currency", "schema_version"}
MONEY = re.compile(r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?\Z")


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Delivery(Strict):
    model_config = ConfigDict(extra="allow")
    transaction_id: Identifier
    merchant: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    schema_version: Identifier

    @model_validator(mode="after")
    def valid_values(self):
        def visit(values, depth=1):
            if depth > 4 or len(values) > 32:
                raise ValueError("At most 32 fields per object and four levels are supported")
            for k, v in values.items():
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,39}", k):
                    raise ValueError("Use identifier field names without dots")
                if isinstance(v, dict):
                    visit(v, depth + 1)
                elif v is not None and (type(v) not in (int, str) or len(str(v)) > 256):
                    raise ValueError("Use decimal strings or integers. Floating point values are not exact")

        visit(self.model_extra)
        return self


class Batch(Strict):
    feed: Identifier
    batch_id: Identifier
    observed_at: datetime
    source: Reference
    rows: list[Delivery] = Field(min_length=1, max_length=MAX_ROWS)
    mode: Literal["local", "openai", "llama"] = "local"
    synthetic: bool = False

    @field_validator("observed_at")
    @classmethod
    def zoned(cls, value):
        if value.tzinfo is None or value.timestamp() > datetime.now(UTC).timestamp() + 300:
            raise ValueError("Use a timestamp with timezone, no more than five minutes in the future")
        return value.astimezone(UTC)


class Settlement(Strict):
    transaction_id: Identifier
    merchant: str = Field(min_length=1, max_length=100)
    currency: Literal["USD"]
    amount_cents: StrictInt = Field(ge=-(10**11), le=10**11)
    commission_cents: StrictInt = Field(ge=-(10**11), le=10**11)


class Ledger(Strict):
    source: Reference
    rows: list[Settlement] = Field(min_length=1, max_length=MAX_ROWS)

    @model_validator(mode="after")
    def unique(self):
        if len({r.transaction_id for r in self.rows}) != len(self.rows):
            raise ValueError("Settlement identities must be unique")
        return self


class Rule(Strict):
    version: Identifier
    field: FieldPath
    unit: Literal["major", "minor"]

    @field_validator("field")
    @classmethod
    def allowed(cls, value):
        if value.split(".")[0] in RESERVED:
            raise ValueError("Identity, version, currency and merchant cannot serve as amounts")
        return value


class Mapping(Strict):
    rules: list[Rule] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def unique(self):
        if len({r.version for r in self.rules}) != len(self.rules):
            raise ValueError("Multiple rules for the same version are ambiguous")
        self.rules.sort(key=lambda r: r.version)
        return self


class Declaration(Mapping):
    feed: Identifier
    reference: Reference
    effective_from: datetime
    effective_until: datetime
    statement: str = Field(min_length=12, max_length=2000)

    @model_validator(mode="after")
    def valid(self):
        if (
            not self.effective_from.tzinfo
            or not self.effective_until.tzinfo
            or self.effective_from >= self.effective_until
        ):
            raise ValueError("The declaration needs a valid time range with timezones")
        return self


def applicable(batch, document):
    if not document or batch["feed"] != document["feed"]:
        return False
    start, end = (datetime.fromisoformat(document[k]) for k in ("effective_from", "effective_until"))
    if not start <= datetime.fromisoformat(batch["observed_at"]) < end:
        return False
    return {r["schema_version"] for r in batch["rows"]} <= {r["version"] for r in document["rules"]}


def fields(row, prefix=""):
    result = set()
    for k, v in row.items():
        if not prefix and k in RESERVED:
            continue
        if isinstance(v, dict):
            result.update(fields(v, prefix + k + "."))
        else:
            result.add(prefix + k)
    return result


def profile(raw):
    groups = {}
    for row in raw:
        group = groups.setdefault(row["schema_version"], {"deliveries": 0, "fields": Counter()})
        group["deliveries"] += 1
        group["fields"].update(sorted(fields(row)))
    return groups


def execute(raw, mapping):
    """Resolve restricted paths only. Never interpret input as SQL, templates, or code."""
    rules = {r.version: r for r in Mapping.model_validate(mapping).rules}
    seen, mapped = {}, []
    for item in raw:
        tx = item["transaction_id"]
        if tx in seen:
            if seen[tx] != item:
                raise ValueError("Conflicting duplicate transaction")
            continue
        seen[tx] = item
        rule = rules.get(item["schema_version"])
        if not rule:
            raise ValueError("No mapping for incoming version")
        value = item
        for part in rule.field.split("."):
            if not isinstance(value, dict) or part not in value:
                raise ValueError("Required amount field is missing")
            value = value[part]
        if not MONEY.fullmatch(str(value)):
            raise ValueError("Invalid amount. Use plain decimal notation with at most two places")
        if rule.unit == "minor" and "." in str(value):
            raise ValueError("Minor units require integers")
        cents = Decimal(str(value)) * (100 if rule.unit == "major" else 1)
        if abs(cents) > 10**11:
            raise ValueError("Transaction limit exceeded")
        mapped.append({**{k: item[k] for k in RESERVED}, "amount": str(int(cents))})
    return execute_patch(mapped, Patch(field="amount", unit="minor"))


def assess(raw, ledger, mapping, supported):
    try:
        rows = execute(raw, mapping)
        error = None
    except ValueError as exc:
        rows, error = [], str(exc)
    checks = validate_rows(rows, ledger, supported)
    # Record the count only. No ledger values are permitted in the agent feedback.
    return rows, {**checks, "execution_error": error, "summary": summarize(rows)}


def edge_probes(mapping, proposal, extra):
    """Generate independent golden probes from the approved declaration, never the proposal."""
    results = []
    for rule in mapping["rules"]:
        for cents in sorted({-1599, -20, 0, 1, 7, 20, 999999, *extra}):
            obj = {
                "transaction_id": "boundary",
                "merchant": "Probe",
                "currency": "USD",
                "schema_version": rule["version"],
            }
            part = obj
            *keys, leaf = rule["field"].split(".")
            for key in keys:
                part = part.setdefault(key, {})
            part[leaf] = str(cents) if rule["unit"] == "minor" else format(Decimal(cents) / 100, ".2f")
            fee = (-1 if cents < 0 else 1) * ((abs(cents) * 750 + 5000) // 10000)
            expected = {
                "transaction_id": "boundary",
                "merchant": "Probe",
                "currency": "USD",
                "amount_cents": cents,
                "commission_cents": fee,
            }
            try:
                actual = execute([obj, obj], proposal)
            except ValueError:
                actual = []
            results.append(
                {
                    "version": rule["version"],
                    "input": part[leaf],
                    "amount_cents": cents,
                    "actual_cents": actual[0]["amount_cents"] if actual else None,
                    "passed": actual == [expected],
                }
            )
        for kind, altered in (
            ("unknown_version", dict(obj, schema_version="__unsupported")),
            ("unsupported_currency", dict(obj, currency="EUR")),
            ("missing_amount", {k: obj[k] for k in RESERVED}),
            ("conflicting_retry", dict(obj, merchant="Other")),
        ):
            try:
                execute([obj, altered] if kind == "conflicting_retry" else [altered], proposal)
                passed = False
            except ValueError:
                passed = True
            results.append({"version": rule["version"], "input": kind, "passed": passed})
    return results
