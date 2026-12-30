"""Regression tests for the REQ-to-test mapping and CI report generator."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAPPING_PATH = PROJECT_ROOT / "doc" / "requirements" / "requirement-tests.json"
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "requirement_traceability.py"
EXPECTED_REQUIREMENTS = {
    "REQ-001",
    "REQ-002",
    "REQ-003",
    "REQ-004",
    "REQ-005",
    "REQ-006",
    "REQ-007",
    "REQ-008",
    "REQ-009",
    "REQ-010",
    "REQ-011",
    "REQ-012",
    "REQ-013",
    "REQ-014",
    "REQ-100",
    "REQ-101",
    "REQ-102",
    "REQ-200",
}


def _mapping() -> dict:
    return json.loads(MAPPING_PATH.read_text(encoding="utf-8"))


def _write_junit(path: Path, cases: list[tuple[str, str, str | None]]) -> None:
    suite = ET.Element("testsuite", {"tests": str(len(cases))})
    for classname, name, failure in cases:
        case = ET.SubElement(suite, "testcase", {"classname": classname, "name": name})
        if failure:
            ET.SubElement(case, "failure", {"message": failure})
    ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def _run_generator(
    junit: Path, output: Path, mapping: Path = MAPPING_PATH
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--mapping",
            str(mapping),
            "--junit",
            str(junit),
            "--output",
            str(output),
            "--pipeline",
            "test-pipeline",
            "--run-id",
            "run-123",
            "--commit",
            "abc123",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_mapping_covers_every_requirement() -> None:
    requirements = _mapping()["requirements"]
    ids = {requirement["id"] for requirement in requirements}
    assert ids == EXPECTED_REQUIREMENTS
    assert all(requirement["tests"] for requirement in requirements)

    requirement_file = PROJECT_ROOT / "agent-memory" / "REQUIREMENT.md"
    if requirement_file.is_file():
        document_ids = set(
            re.findall(
                r"^### (REQ-\d+)", requirement_file.read_text(encoding="utf-8"), re.M
            )
        )
        assert document_ids <= ids


def test_report_marks_all_mapped_tests_passed(tmp_path: Path) -> None:
    cases = []
    for requirement in _mapping()["requirements"]:
        for node in requirement["tests"]:
            classname, name = node.split("::", 1)
            cases.append((classname, name, None))
    junit = tmp_path / "junit.xml"
    output = tmp_path / "report.md"
    _write_junit(junit, cases)

    result = _run_generator(junit, output)

    assert result.returncode == 0, result.stderr
    report = output.read_text(encoding="utf-8")
    assert "test-pipeline" in report
    assert "run-123" in report
    assert "abc123" in report
    for requirement in _mapping()["requirements"]:
        assert requirement["id"] in report
    assert "PASS" in report


def test_report_marks_missing_and_failed_tests(tmp_path: Path) -> None:
    mapping = tmp_path / "mapping.json"
    mapping.write_text(
        json.dumps(
            {
                "requirements": [
                    {
                        "id": "REQ-TEST",
                        "title": "Traceability test",
                        "tests": [
                            "tests.unit.test_example::test_pass",
                            "tests.unit.test_example::test_fail",
                            "tests.unit.test_example::test_missing",
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    junit = tmp_path / "junit.xml"
    output = tmp_path / "report.md"
    _write_junit(
        junit,
        [
            ("tests.unit.test_example", "test_pass", None),
            ("tests.unit.test_example", "test_fail", "expected failure"),
        ],
    )

    result = _run_generator(junit, output, mapping)

    assert result.returncode == 1
    report = output.read_text(encoding="utf-8")
    assert "REQ-TEST" in report
    assert "FAIL" in report
    assert "MISSING" in report
    assert "test_fail" in report


def test_report_rejects_xml_entities(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    output = tmp_path / "report.md"
    junit.write_text(
        '<!DOCTYPE testsuite [<!ENTITY xxe "secret">]><testsuite></testsuite>',
        encoding="utf-8",
    )

    result = _run_generator(junit, output)

    assert result.returncode == 2
    assert not output.exists()
