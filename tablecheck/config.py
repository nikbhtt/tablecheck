"""Load and validate the YAML test file."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
KINDS = {
    "not_null", "unique", "accepted_values", "relationships", "freshness",
    "row_count", "expression", "unique_combination", "range",
}
COLUMN_KINDS = {"not_null", "unique", "accepted_values", "relationships", "range"}


class ConfigError(ValueError):
    pass


def ident(name: str, what: str) -> str:
    if not isinstance(name, str) or not IDENT.match(name):
        raise ConfigError(f"invalid {what} name: {name!r}")
    return name


@dataclass
class Check:
    table: str
    kind: str
    column: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    severity: str = "error"
    where: str | None = None
    name: str = ""

    def label(self) -> str:
        if self.name:
            return self.name
        target = f"{self.table}.{self.column}" if self.column else self.table
        return f"{self.kind}:{target}"


def _check(table: str, column: str | None, spec: Any) -> Check:
    if isinstance(spec, str):
        kind, params = spec, {}
    elif isinstance(spec, dict) and len(spec) == 1:
        kind, params = next(iter(spec.items()))
        params = dict(params or {}) if not isinstance(params, list) else {"values": params}
    else:
        raise ConfigError(f"cannot read test {spec!r} on {table}")
    if kind not in KINDS:
        raise ConfigError(f"unknown test '{kind}' on {table}")
    if kind in COLUMN_KINDS and column is None:
        raise ConfigError(f"'{kind}' must be declared under a column of {table}")
    severity = params.pop("severity", "error")
    if severity not in ("error", "warn"):
        raise ConfigError(f"severity must be error or warn, got {severity!r}")
    where = params.pop("where", None)
    name = params.pop("name", "")
    if kind == "accepted_values" and not params.get("values"):
        raise ConfigError(f"accepted_values on {table}.{column} needs values")
    if kind == "relationships":
        ident(params.get("to", ""), "relationships target table")
        ident(params.get("field", ""), "relationships target column")
    if kind == "freshness":
        ident(params.get("column", ""), "freshness column")
        if not any(k in params for k in ("warn_after_hours", "error_after_hours")):
            raise ConfigError(f"freshness on {table} needs warn_after_hours or error_after_hours")
    if kind == "unique_combination":
        cols = params.get("columns") or []
        if len(cols) < 2:
            raise ConfigError(f"unique_combination on {table} needs at least two columns")
        for c in cols:
            ident(c, "column")
    if kind == "expression" and not params.get("expr"):
        raise ConfigError(f"expression test on {table} needs expr")
    if kind == "range" and "min" not in params and "max" not in params:
        raise ConfigError(f"range on {table}.{column} needs min or max")
    return Check(table, kind, column, params, severity, where, name)


def load(path: str | Path) -> list[Check]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return parse(data)


def parse(data: dict) -> list[Check]:
    checks: list[Check] = []
    for t in data.get("tables") or []:
        table = ident(t.get("name", ""), "table")
        for spec in t.get("tests") or []:
            checks.append(_check(table, None, spec))
        for col in t.get("columns") or []:
            cname = ident(col.get("name", ""), "column")
            for spec in col.get("tests") or []:
                checks.append(_check(table, cname, spec))
    if not checks:
        raise ConfigError("no tests found")
    return checks
