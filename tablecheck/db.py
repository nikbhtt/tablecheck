"""Tiny DB-API wrapper for DuckDB and SQLite."""
from __future__ import annotations

import sqlite3
from typing import Any


class Database:
    def __init__(self, url: str):
        if url.startswith("sqlite:///"):
            self.dialect = "sqlite"
            self.con = sqlite3.connect(url[len("sqlite:///"):])
        elif url.startswith("duckdb:///") or url.endswith((".duckdb", ".db")) or url == ":memory:":
            import duckdb

            path = url[len("duckdb:///"):] if url.startswith("duckdb:///") else url
            self.dialect = "duckdb"
            self.con = duckdb.connect(path)
        else:
            raise ValueError("use sqlite:///path.db or duckdb:///path.duckdb")

    def rows(self, sql: str, params: list[Any] | None = None) -> list[tuple]:
        cur = self.con.execute(sql, params or [])
        return [tuple(r) for r in cur.fetchall()]

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        r = self.rows(sql, params)
        return r[0][0] if r else None

    def columns(self, sql: str) -> list[str]:
        cur = self.con.execute(sql)
        return [d[0] for d in cur.description]

    def close(self) -> None:
        self.con.close()
