"""Console, JSON and JUnit XML output."""
from __future__ import annotations

import json
from xml.sax.saxutils import escape, quoteattr

from .runner import Result, summary

MARK = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "error": "ERROR"}


def text(results: list[Result], show_samples: bool = True) -> str:
    lines = []
    for r in results:
        lines.append(f"{MARK[r.status]:<6}{r.check.label():<48}{r.message}")
        if show_samples and r.sample and r.status != "pass":
            lines.append("        " + " | ".join(r.sample_columns))
            for row in r.sample[:3]:
                lines.append("        " + " | ".join("NULL" if v is None else str(v) for v in row))
    s = summary(results)
    def n(k, word):
        return f"{s[k]} {word}{'' if s[k] == 1 else 's'}"
    lines.append(f"\n{n('total', 'test')}: {s['pass']} passed, {s['fail']} failed, "
                 f"{n('warn', 'warning')}, {n('error', 'error')}")
    return "\n".join(lines)


def to_json(results: list[Result]) -> str:
    return json.dumps({
        "summary": summary(results),
        "results": [{
            "test": r.check.label(), "table": r.check.table, "column": r.check.column,
            "kind": r.check.kind, "severity": r.check.severity, "status": r.status,
            "failures": r.failures, "message": r.message,
            "sample": [dict(zip(r.sample_columns, map(lambda v: None if v is None else str(v), row)))
                       for row in r.sample],
            "seconds": round(r.seconds, 4),
        } for r in results],
    }, indent=2)


def junit(results: list[Result], suite: str = "tablecheck") -> str:
    s = summary(results)
    total_time = sum(r.seconds for r in results)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<testsuite name={quoteattr(suite)} tests="{s["total"]}" failures="{s["fail"]}" '
           f'errors="{s["error"]}" skipped="0" time="{total_time:.3f}">']
    for r in results:
        head = (f'  <testcase classname={quoteattr(r.check.table)} name={quoteattr(r.check.label())} '
                f'time="{r.seconds:.3f}"')
        if r.status == "pass":
            out.append(head + "/>")
            continue
        out.append(head + ">")
        if r.status == "fail":
            out.append(f"    <failure message={quoteattr(r.message)}>{escape(r.sql)}</failure>")
        elif r.status == "error":
            out.append(f"    <error message={quoteattr(r.message)}/>")
        else:
            out.append(f"    <system-out>{escape('warning: ' + r.message)}</system-out>")
        out.append("  </testcase>")
    out.append("</testsuite>")
    return "\n".join(out) + "\n"
