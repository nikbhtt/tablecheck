"""Turn each check into SQL, run it, and collect results."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .config import Check
from .db import Database


@dataclass
class Result:
    check: Check
    status: str  # pass | fail | warn | error
    failures: int = 0
    message: str = ""
    sample: list[tuple] = field(default_factory=list)
    sample_columns: list[str] = field(default_factory=list)
    seconds: float = 0.0
    sql: str = ""


def q(name: str) -> str:
    return ".".join(f'"{p}"' for p in name.split("."))


def _where(c: Check, extra: str = "") -> str:
    parts = [p for p in (f"({c.where})" if c.where else "", extra) if p]
    return (" WHERE " + " AND ".join(parts)) if parts else ""


def failing_sql(c: Check) -> tuple[str, list[Any]]:
    """SQL that returns the failing rows (empty result = pass)."""
    t = q(c.table)
    col = q(c.column) if c.column else None
    p = c.params
    if c.kind == "not_null":
        return f"SELECT * FROM {t}{_where(c, f'{col} IS NULL')}", []
    if c.kind == "unique":
        return (f"SELECT {col}, COUNT(*) AS n FROM {t}{_where(c, f'{col} IS NOT NULL')} "
                f"GROUP BY {col} HAVING COUNT(*) > 1 ORDER BY n DESC"), []
    if c.kind == "unique_combination":
        cols = ", ".join(q(x) for x in p["columns"])
        return (f"SELECT {cols}, COUNT(*) AS n FROM {t}{_where(c)} "
                f"GROUP BY {cols} HAVING COUNT(*) > 1 ORDER BY n DESC"), []
    if c.kind == "accepted_values":
        vals = list(p["values"])
        marks = ", ".join("?" for _ in vals)
        return (f"SELECT {col}, COUNT(*) AS n FROM {t}"
                f"{_where(c, f'{col} IS NOT NULL AND {col} NOT IN ({marks})')} GROUP BY {col} ORDER BY n DESC"), vals
    if c.kind == "relationships":
        parent, field_ = q(p["to"]), q(p["field"])
        return (f"SELECT child.* FROM {t} AS child"
                f"{_where(c, f'child.{col} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {parent} AS parent WHERE parent.{field_} = child.{col})')}"), []
    if c.kind == "range":
        conds, params = [], []
        if "min" in p:
            conds.append(f"{col} < ?")
            params.append(p["min"])
        if "max" in p:
            conds.append(f"{col} > ?")
            params.append(p["max"])
        return f"SELECT * FROM {t}{_where(c, '(' + ' OR '.join(conds) + ')')}", params
    if c.kind == "expression":
        expr = p["expr"]
        return f"SELECT * FROM {t}{_where(c, f'NOT ({expr})')}", []
    raise ValueError(c.kind)


def _parse_ts(v: Any) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        dt = v
    else:
        s = str(v).replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def run_check(db: Database, c: Check, now: datetime, sample_size: int = 5) -> Result:
    start = time.perf_counter()
    try:
        if c.kind == "freshness":
            sql = f"SELECT MAX({q(c.params['column'])}) FROM {q(c.table)}{_where(c)}"
            latest = _parse_ts(db.scalar(sql))
            if latest is None:
                return Result(c, "fail", 1, "no rows or unreadable timestamp", sql=sql,
                              seconds=time.perf_counter() - start)
            age_h = (now - latest).total_seconds() / 3600
            err, warn = c.params.get("error_after_hours"), c.params.get("warn_after_hours")
            msg = f"latest {latest.isoformat()} is {age_h:.1f} h old"
            if err is not None and age_h > err:
                status = "fail"
            elif warn is not None and age_h > warn:
                status = "warn"
            else:
                status = "pass"
            if status == "fail" and c.severity == "warn":
                status = "warn"
            return Result(c, status, 0 if status == "pass" else 1, msg, sql=sql,
                          seconds=time.perf_counter() - start)
        if c.kind == "row_count":
            sql = f"SELECT COUNT(*) FROM {q(c.table)}{_where(c)}"
            n = int(db.scalar(sql))
            lo, hi = c.params.get("min"), c.params.get("max")
            bad = (lo is not None and n < lo) or (hi is not None and n > hi)
            status = ("warn" if c.severity == "warn" else "fail") if bad else "pass"
            return Result(c, status, 1 if bad else 0, f"{n} rows", sql=sql,
                          seconds=time.perf_counter() - start)
        sql, params = failing_sql(c)
        count_sql = f"SELECT COUNT(*) FROM ({sql}) AS failing"
        n = int(db.scalar(count_sql, params))
        sample, cols = [], []
        if n:
            sample = db.rows(f"{sql} LIMIT {int(sample_size)}", params)
            cols = [d[0] for d in db.con.execute(f"{sql} LIMIT 0", params).description]
            status = "warn" if c.severity == "warn" else "fail"
            noun = "group" if c.kind in ("unique", "unique_combination", "accepted_values") else "row"
            msg = f"{n} failing {noun}{'s' if n != 1 else ''}"
        else:
            status, msg = "pass", "ok"
        return Result(c, status, n, msg, sample, cols, time.perf_counter() - start, sql)
    except Exception as exc:  # broken SQL, missing table, etc.
        return Result(c, "error", 0, f"{type(exc).__name__}: {exc}", seconds=time.perf_counter() - start)


def run(db: Database, checks: list[Check], now: datetime | None = None,
        select: str | None = None) -> list[Result]:
    now = now or datetime.now(timezone.utc)
    chosen = [c for c in checks if not select or c.table == select or c.label() == select]
    return [run_check(db, c, now) for c in chosen]


def summary(results: list[Result]) -> dict[str, int]:
    out = {"pass": 0, "fail": 0, "warn": 0, "error": 0}
    for r in results:
        out[r.status] += 1
    out["total"] = len(results)
    return out
