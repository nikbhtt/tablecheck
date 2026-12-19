# tablecheck

Small data teams load tables every day and find out something broke when a dashboard looks wrong: an order
with a customer that does not exist, a duplicated order ID, a new status value nobody mapped, or a load that
silently stopped two days ago.

tablecheck lets you write those expectations once in YAML, next to your pipeline, and run them against
DuckDB or SQLite after every load. Failures show the offending rows, the run writes JUnit XML so CI shows each
test, and the exit code stops the pipeline when something is wrong. No dbt project is needed.

## Tests you can declare

| Test | Where | Fails when |
| --- | --- | --- |
| `not_null` | column | the column is NULL |
| `unique` | column | a non-NULL value appears more than once (sample shows the value and count) |
| `accepted_values` | column | a non-NULL value is not in `values` |
| `relationships` | column | a non-NULL value has no matching row in `to.field` (orphan foreign key) |
| `range` | column | the value is below `min` or above `max` |
| `unique_combination` | table | a combination of `columns` appears more than once |
| `expression` | table | a row does not satisfy the SQL condition `expr` |
| `row_count` | table | the row count is outside `min` / `max` |
| `freshness` | table | the newest `column` value is older than `warn_after_hours` / `error_after_hours` |

Every test also accepts `severity: warn` (report it but do not fail the run), `where:` (only test some rows)
and `name:` (a readable label).

```yaml
tables:
  - name: orders
    tests:
      - freshness: {column: loaded_at, warn_after_hours: 24, error_after_hours: 48}
    columns:
      - name: order_id
        tests: [not_null, unique]
      - name: customer_id
        tests:
          - relationships: {to: customers, field: customer_id}
      - name: amount
        tests:
          - range: {min: 0, where: "status <> 'refunded'"}
```

## Quick start

```bash
pip install -e ".[dev]"
python examples/make_example.py examples/shop.duckdb     # made-up shop warehouse with planted problems
tablecheck run --db duckdb:///examples/shop.duckdb --tests examples/tests.yml \
  --now 2026-12-18T12:00:00+00:00 --junit out/results.xml --json out/results.json
```

Real output (shortened):

```
PASS  row_count:customers                             40 rows
WARN  not_null:customers.email                        1 failing row
        customer_id | email | country | created_at
        8 | NULL | IN | 2026-10-10 09:00:00
FAIL  unique:customers.email                          1 failing group
        email | n
        user19@example.com | 2
PASS  freshness:orders                                latest 2026-12-17T23:30:00+00:00 is 12.5 h old
FAIL  unique:orders.order_id                          1 failing group
FAIL  relationships:orders.customer_id                1 failing row
FAIL  accepted_values:orders.status                   1 failing group
FAIL  range:orders.amount                             1 failing row
FAIL  unique_combination:order_items                  1 failing group

17 tests: 10 passed, 6 failed, 1 warning, 0 errors
```

All six planted problems and the missing email are found. Exit codes: `0` all passed (warnings allowed
unless `--warn-as-error`), `1` a test failed or could not run, `2` the YAML is invalid.

Options: `--select orders` runs one table (or one test label), `-q` hides the sample rows, `--now` fixes the
clock for repeatable freshness checks. Databases: `duckdb:///path.duckdb` or `sqlite:///path.db`.

## How it works

* Each test becomes one SQL query that returns the failing rows; the count and the first five rows are kept.
* Table and column names must be plain identifiers and are quoted; values (accepted values, min, max) are
  bound as parameters, never pasted into SQL. `expr` and `where` are SQL you write yourself in your own test
  file, so treat the YAML like code and review it.
* A test that cannot run (missing table, broken expression) is reported as an error, the other tests still run.
* NULLs only fail `not_null`; the other column tests ignore them, so each problem is reported once.

## Run it in CI

Add a step after your load job and publish `out/results.xml` with any JUnit reporter. This repo's own CI runs
the unit tests on Python 3.10 and 3.12, then runs the example and checks that exactly 6 failures and 1 warning
are found.

## Tests

```bash
pytest -q   # 15 tests
```

## License

MIT
