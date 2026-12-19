from datetime import datetime, timezone
import sqlite3
import xml.etree.ElementTree as ET
import json

import duckdb
import pytest

from tablecheck import config, report
from tablecheck.cli import main
from tablecheck.db import Database
from tablecheck.runner import run, summary

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "wh.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE c (id INTEGER, email VARCHAR, tier VARCHAR)")
    con.execute("INSERT INTO c VALUES (1,'a@x.com','gold'),(2,NULL,'silver'),(3,'a@x.com','platinum'),(4,'d@x.com',NULL)")
    con.execute("CREATE TABLE o (id INTEGER, cid INTEGER, amt DOUBLE, st VARCHAR, loaded TIMESTAMP)")
    con.execute("INSERT INTO o VALUES (10,1,5,'paid','2026-12-18 06:00'),(11,9,7,'paid','2026-12-18 07:00'),"
                "(12,2,-3,'refunded','2026-12-18 08:00'),(13,NULL,-1,'paid','2026-12-18 09:00')")
    con.close()
    d = Database(f"duckdb:///{path}")
    yield d
    d.close()


def checks(yml):
    import yaml
    return config.parse(yaml.safe_load(yml))


def by_label(results):
    return {r.check.label(): r for r in results}


def test_column_tests_find_planted_problems(db):
    res = by_label(run(db, checks("""
tables:
  - name: c
    columns:
      - name: id
        tests: [not_null, unique]
      - name: email
        tests: [not_null, unique]
      - name: tier
        tests: [{accepted_values: {values: [gold, silver]}}]
"""), now=NOW))
    assert res["not_null:c.id"].status == "pass"
    assert res["unique:c.id"].status == "pass"
    assert res["not_null:c.email"].failures == 1
    assert res["unique:c.email"].failures == 1 and res["unique:c.email"].sample[0] == ("a@x.com", 2)
    tier = res["accepted_values:c.tier"]
    assert tier.failures == 1 and tier.sample[0][0] == "platinum"  # NULL is not an accepted_values failure


def test_relationships_ignores_null_and_reports_orphans(db):
    res = run(db, checks("""
tables:
  - name: o
    columns:
      - name: cid
        tests: [{relationships: {to: c, field: id}}]
"""), now=NOW)
    assert res[0].status == "fail" and res[0].failures == 1
    assert res[0].sample[0][0] == 11


def test_range_with_where_filter_and_warn_severity(db):
    res = run(db, checks("""
tables:
  - name: o
    columns:
      - name: amt
        tests: [{range: {min: 0, where: "st <> 'refunded'", severity: warn}}]
"""), now=NOW)
    assert res[0].status == "warn"
    assert res[0].failures == 1  # the refunded -3 is excluded, only -1 counts


def test_freshness_thresholds(db):
    yml = """
tables:
  - name: o
    tests: [{freshness: {column: loaded, warn_after_hours: 2, error_after_hours: 6}}]
"""
    assert run(db, checks(yml), now=NOW)[0].status == "warn"           # 3 h old
    later = datetime(2026, 12, 18, 20, 0, tzinfo=timezone.utc)
    assert run(db, checks(yml), now=later)[0].status == "fail"         # 11 h old
    early = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert run(db, checks(yml), now=early)[0].status == "pass"


def test_row_count_expression_and_unique_combination(db):
    res = by_label(run(db, checks("""
tables:
  - name: o
    tests:
      - row_count: {min: 5}
      - expression: {expr: "amt > 0 OR st = 'refunded'", name: positive amounts}
      - unique_combination: {columns: [cid, st]}
"""), now=NOW))
    assert res["row_count:o"].status == "fail" and res["row_count:o"].message == "4 rows"
    assert res["positive amounts"].failures == 1
    assert res["unique_combination:o"].status == "pass"


def test_broken_sql_is_an_error_not_a_crash(db):
    res = run(db, checks("""
tables:
  - name: missing_table
    columns:
      - name: id
        tests: [not_null]
"""), now=NOW)
    assert res[0].status == "error" and "missing_table" in res[0].message


@pytest.mark.parametrize("bad", [
    "tables: [{name: 'c; DROP TABLE c', columns: [{name: id, tests: [not_null]}]}]",
    "tables: [{name: c, columns: [{name: id, tests: [made_up_test]}]}]",
    "tables: [{name: c, tests: [not_null]}]",
    "tables: [{name: c, columns: [{name: id, tests: [{accepted_values: {}}]}]}]",
    "tables: [{name: c, columns: [{name: id, tests: [{not_null: {severity: fatal}}]}]}]",
])
def test_config_rejects_bad_input(bad):
    import yaml
    with pytest.raises(config.ConfigError):
        config.parse(yaml.safe_load(bad))


def test_values_are_bound_not_pasted(db):
    res = run(db, checks("""
tables:
  - name: c
    columns:
      - name: tier
        tests: [{accepted_values: {values: ["gold') OR 1=1 --", silver]}}]
"""), now=NOW)
    # the odd value is treated as a literal, so gold and platinum still fail
    assert res[0].failures == 2


def test_sqlite_backend(tmp_path):
    p = tmp_path / "s.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE t (id INTEGER, v TEXT)")
    con.executemany("INSERT INTO t VALUES (?, ?)", [(1, "a"), (1, "b"), (2, None)])
    con.commit()
    con.close()
    d = Database(f"sqlite:///{p}")
    res = by_label(run(d, checks("tables: [{name: t, columns: [{name: id, tests: [unique]}, {name: v, tests: [not_null]}]}]"), now=NOW))
    d.close()
    assert res["unique:t.id"].failures == 1 and res["not_null:t.v"].failures == 1


def test_junit_and_json_reports(db):
    results = run(db, checks("""
tables:
  - name: c
    columns:
      - name: id
        tests: [unique]
      - name: email
        tests: [{not_null: {severity: warn}}, unique]
"""), now=NOW)
    root = ET.fromstring(report.junit(results))
    assert root.get("tests") == "3" and root.get("failures") == "1"
    assert len(root.findall(".//failure")) == 1
    data = json.loads(report.to_json(results))
    assert data["summary"] == summary(results) == {"pass": 1, "fail": 1, "warn": 1, "error": 0, "total": 3}


def test_cli_exit_codes(db, tmp_path):
    url = f"duckdb:///{db.con.execute('PRAGMA database_list').fetchall()[0][2]}"
    db.close()
    ok = tmp_path / "ok.yml"
    ok.write_text("tables: [{name: c, columns: [{name: id, tests: [unique]}]}]")
    warn = tmp_path / "warn.yml"
    warn.write_text("tables: [{name: c, columns: [{name: email, tests: [{not_null: {severity: warn}}]}]}]")
    bad = tmp_path / "bad.yml"
    bad.write_text("tables: [{name: c, columns: [{name: email, tests: [unique]}]}]")
    junit = tmp_path / "r.xml"
    assert main(["run", "--db", url, "--tests", str(ok), "--junit", str(junit)]) == 0
    assert junit.exists()
    assert main(["run", "--db", url, "--tests", str(warn)]) == 0
    assert main(["run", "--db", url, "--tests", str(warn), "--warn-as-error"]) == 1
    assert main(["run", "--db", url, "--tests", str(bad)]) == 1
    (tmp_path / "broken.yml").write_text("tables: [{name: c, tests: [not_null]}]")
    assert main(["run", "--db", url, "--tests", str(tmp_path / "broken.yml")]) == 2
