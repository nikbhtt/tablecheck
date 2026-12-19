"""tablecheck run --db duckdb:///wh.duckdb --tests tests.yml [--junit out.xml] [--json out.json]"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import config, report
from .db import Database
from .runner import run, summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tablecheck", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the tests")
    r.add_argument("--db", required=True, help="duckdb:///file.duckdb or sqlite:///file.db")
    r.add_argument("--tests", required=True, help="YAML file with table tests")
    r.add_argument("--select", help="only one table or one test label")
    r.add_argument("--junit", help="write JUnit XML here (for CI)")
    r.add_argument("--json", help="write a JSON report here")
    r.add_argument("--now", help="ISO time to use as 'now' for freshness (for repeatable runs)")
    r.add_argument("--warn-as-error", action="store_true", help="exit 1 on warnings too")
    r.add_argument("-q", "--quiet", action="store_true", help="no failing-row samples")
    a = ap.parse_args(argv)

    try:
        checks = config.load(a.tests)
    except config.ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    db = Database(a.db)
    try:
        results = run(db, checks, now=now, select=a.select)
    finally:
        db.close()
    print(report.text(results, show_samples=not a.quiet))
    if a.junit:
        Path(a.junit).write_text(report.junit(results), encoding="utf-8")
    if a.json:
        Path(a.json).write_text(report.to_json(results), encoding="utf-8")
    s = summary(results)
    bad = s["fail"] + s["error"] + (s["warn"] if a.warn_as_error else 0)
    return 1 if bad else 0
