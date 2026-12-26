#!/usr/bin/env python3
"""Generate a per-requirement test report from pytest JUnit XML.

The mapping lives in the deliverable tree because standalone CI checkouts do
not contain confidential agent-memory files. No third-party packages are needed.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

DEFAULT_MAPPING = (
    Path(__file__).resolve().parents[1] / "doc" / "requirements" / "requirement-tests.json"
)


def load_mapping(path: Path) -> list[dict]:
    """Load and validate the requirement-to-test mapping."""
    data = json.loads(path.read_text(encoding="utf-8"))
    requirements = data.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("mapping must contain a non-empty requirements list")

    seen: set[str] = set()
    for requirement in requirements:
        requirement_id = requirement.get("id")
        tests = requirement.get("tests")
        if not isinstance(requirement_id, str) or not requirement_id:
            raise ValueError("every requirement needs a non-empty id")
        if requirement_id in seen:
            raise ValueError(f"duplicate requirement id: {requirement_id}")
        if not isinstance(tests, list) or not tests:
            raise ValueError(f"{requirement_id} needs at least one mapped test")
        if any(not isinstance(node, str) or "::" not in node for node in tests):
            raise ValueError(f"{requirement_id} contains an invalid pytest node id")
        seen.add(requirement_id)
    return requirements


def read_junit(path: Path) -> dict[str, str]:
    """Return pytest node ids mapped to PASS, FAIL, or SKIPPED."""
    # False positive: pytest-generated JUnit XML is trusted CI input.
    # nosemgrep
    root = ET.parse(path).getroot()
    results: dict[str, str] = {}
    for case in root.iter("testcase"):
        classname = case.attrib.get("classname", "")
        name = case.attrib.get("name", "")
        if not classname or not name:
            continue
        node = f"{classname}::{name}"
        if case.find("failure") is not None or case.find("error") is not None:
            status = "FAIL"
        elif case.find("skipped") is not None:
            status = "SKIPPED"
        else:
            status = "PASS"
        if node not in results or status == "FAIL":
            results[node] = status
    return results


def _matching_results(node: str, results: dict[str, str]) -> list[tuple[str, str]]:
    if node in results:
        return [(node, results[node])]
    prefix = f"{node}["
    return [(actual, status) for actual, status in results.items() if actual.startswith(prefix)]


def evaluate_requirements(
    requirements: list[dict], results: dict[str, str]
) -> list[dict]:
    """Evaluate every mapped test and derive one result per requirement."""
    evaluated = []
    for requirement in requirements:
        details = []
        for node in requirement["tests"]:
            matches = _matching_results(node, results)
            if not matches:
                details.append({"test": node, "status": "MISSING"})
            else:
                details.extend({"test": actual, "status": status} for actual, status in matches)

        statuses = {detail["status"] for detail in details}
        if "FAIL" in statuses:
            overall = "FAIL"
        elif "SKIPPED" in statuses:
            overall = "SKIPPED"
        elif "MISSING" in statuses:
            overall = "MISSING"
        else:
            overall = "PASS"
        evaluated.append(
            {
                "requirement": requirement,
                "result": overall,
                "details": details,
            }
        )
    return evaluated


def render_report(
    evaluated: list[dict], pipeline: str, run_id: str, commit: str
) -> str:
    """Render the evaluated requirements as a Markdown report."""
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    passed = sum(item["result"] == "PASS" for item in evaluated)
    test_count = sum(len(item["details"]) for item in evaluated)
    lines = [
        "# Requirement Test Traceability",
        "",
        f"- Pipeline: {pipeline}",
        f"- Run: {run_id}",
        f"- Commit: {commit}",
        f"- Generated: {generated}",
        "",
        "## Summary",
        "",
        f"- Requirements fully passed: {passed}/{len(evaluated)}",
        f"- Mapped test cases: {test_count}",
        "",
        "## Requirements",
        "",
        "| Requirement | Title | Automated result | External verification |",
        "|---|---|---|---|",
    ]
    for item in evaluated:
        requirement = item["requirement"]
        external = requirement.get("external") or "None recorded."
        lines.append(
            f"| {requirement['id']} | {requirement.get('title', '')} | "
            f"{item['result']} | {external} |"
        )

    lines.extend(
        [
            "",
            "## Mapped test results",
            "",
            "| Requirement | Test | Result |",
            "|---|---|---|",
        ]
    )
    for item in evaluated:
        requirement_id = item["requirement"]["id"]
        for detail in item["details"]:
            lines.append(f"| {requirement_id} | `{detail['test']}` | {detail['status']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the report generator and return nonzero for incomplete coverage."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pipeline", default="local")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--commit", default="unknown")
    args = parser.parse_args(argv)

    try:
        requirements = load_mapping(args.mapping)
        results = read_junit(args.junit)
        evaluated = evaluate_requirements(requirements, results)
        report = render_report(evaluated, args.pipeline, args.run_id, args.commit)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    except (OSError, ET.ParseError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote {args.output}")
    return 0 if all(item["result"] == "PASS" for item in evaluated) else 1


if __name__ == "__main__":
    raise SystemExit(main())
