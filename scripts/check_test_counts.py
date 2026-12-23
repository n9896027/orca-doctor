"""Verify flat pytest JUnit or Node 22/26 TAP reports against a reviewed test set."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

Identities = set[tuple[str, ...]]


def add_case(cases: Identities, *parts: str) -> None:
    key = tuple(value.strip() for value in parts)
    if not all(key) or key in cases:
        raise ValueError("empty or duplicate test identity")
    cases.add(key)


def junit_cases(text: str) -> Identities:
    root = ET.fromstring(text)
    # Pytest normally omits these attributes. Do not count non-passing
    # outcomes from other JUnit producers even when the counters say zero.
    for node in root.iter():
        for attribute, raw in node.attrib.items():
            key = attribute.rsplit("}", 1)[-1].lower()
            value = raw.strip().lower()
            if key in {"status", "result", "outcome"} and value not in {"pass", "passed", "success", "run"}:
                raise ValueError(f"unexpected JUnit {key}")
            if key in {"disabled", "skipped", "errors", "failures", "error", "failure", "skip", "failed",
                       "ignored", "cancelled", "pending", "notrun", "todo"} and value not in {"0", "false"}:
                raise ValueError(f"nonzero JUnit {key}")
        if node.tag in {"error", "failure", "skipped", "disabled"}:
            raise ValueError("JUnit non-passing result")
    if root.tag == "testsuites" and len(root) == 1:
        for field in ("tests", "failures", "errors", "skipped"):
            if field in root.attrib and root.get(field) != root[0].get(field):
                raise ValueError(f"JUnit aggregate {field} disagrees with the suite")
        root = root[0]
    if root.tag != "testsuite":
        raise ValueError("expected one pytest testsuite")
    records = root.findall("testcase")
    if len(records) != len(root) or root.get("tests") != str(len(records)) or root.findall(".//testcase") != records:
        raise ValueError("JUnit total does not match the testcase records")
    for field in ("failures", "errors", "skipped"):
        if root.get(field) != "0":
            raise ValueError(f"JUnit {field} must be present and zero")
    cases: Identities = set()
    for case in records:
        if any(child.tag not in ("system-out", "system-err", "properties") for child in case):
            raise ValueError("unexpected JUnit testcase child")
        add_case(cases, case.get("classname", ""), case.get("name", ""))
    return cases


def _node_spec_cases(lines: list[str]) -> Identities:
    cases: Identities = set()
    counters: dict[str, int] = {}
    in_summary = False
    for line in lines:
        if not line:
            continue
        # Node 22/26 can emit loader deprecation lines before test results.
        if not cases and not counters and re.fullmatch(
            r"(?:#\s*)?\((?:node:\d+\) \[DEP\d+\] DeprecationWarning: .+|Use .+--trace-deprecation .+\))", line
        ):
            continue
        passed = re.fullmatch(r"✔ (.+) \(\d+(?:\.\d+)?ms\)", line)
        if passed:
            if in_summary:
                raise ValueError("test result after spec summary")
            add_case(cases, passed[1])
            continue
        field = re.fullmatch(r"ℹ (tests|suites|pass|fail|cancelled|skipped|todo) (\d+)", line)
        if field:
            if not cases or field[1] in counters:
                raise ValueError("misplaced or duplicate spec counter")
            in_summary = True
            counters[field[1]] = int(field[2])
            continue
        if in_summary and re.fullmatch(
            r"ℹ duration_ms \d+(?:\.\d+)?|[1-9]\d* test file\(s\) passed \(node\)\.", line
        ):
            continue
        raise ValueError("non-passing or unexpected spec output")
    count = len(cases)
    expected = {"tests": count, "suites": 0, "pass": count, "fail": 0, "cancelled": 0, "skipped": 0, "todo": 0}
    if count < 1 or counters != expected:
        raise ValueError("spec pass records and clean summary must agree")
    return cases


def tap_cases(text: str) -> Identities:
    lines = text.splitlines()
    if not lines:
        raise ValueError("expected Node TAP version 13 or spec output")
    if lines[0] != "TAP version 13":
        return _node_spec_cases(lines)
    cases: Identities = set()
    plan = None
    pending = None
    counters: dict[str, int] = {}
    diagnostics = False
    for line in lines[1:]:
        if not line:
            continue
        if diagnostics:
            if line == "  ...":
                diagnostics = False
            elif not re.fullmatch(r"  (duration_ms: \d+(?:\.\d+)?|type: 'test')", line):
                raise ValueError("unexpected or nested TAP diagnostic")
            continue
        if line == "  ---" and cases and plan is None and pending is None:
            diagnostics = True
            continue
        # Node 26 can include loader deprecation diagnostics before any results.
        if not cases and pending is None and plan is None and re.fullmatch(
            r"# \((?:node:\d+\) \[DEP\d+\] DeprecationWarning: .+|Use .+--trace-deprecation .+\))", line
        ):
            continue
        if line.startswith("# Subtest: "):
            if pending is not None or plan is not None:
                raise ValueError("misplaced TAP subtest")
            pending = line[len("# Subtest: "):].strip()
            continue
        result = re.fullmatch(r"ok ([1-9]\d*) - (.+)", line)
        if result:
            if plan is not None or int(result[1]) != len(cases) + 1 or re.search(r"#\s*(skip|todo)\b", line, re.I):
                raise ValueError("invalid sequence, skipped or TODO test in TAP")
            if pending is not None and pending != result[2].strip():
                raise ValueError("TAP subtest name disagrees with its result")
            add_case(cases, result[2])
            pending = None
            continue
        if re.fullmatch(r"1\.\.\d+", line):
            if plan is not None or pending is not None:
                raise ValueError("duplicate plan or unfinished TAP subtest")
            plan = int(line[3:])
            continue
        field = re.fullmatch(r"# (tests|suites|pass|fail|cancelled|skipped|todo) (\d+)", line)
        if field:
            if plan is None or field[1] in counters:
                raise ValueError("misplaced or duplicate TAP counter")
            counters[field[1]] = int(field[2])
            continue
        if plan is not None and re.fullmatch(r"# duration_ms \d+(?:\.\d+)?|[1-9]\d* test file\(s\) passed \(node\)\.", line):
            continue
        raise ValueError("non-passing or unexpected TAP output")
    count = len(cases)
    expected = {"tests": count, "suites": 0, "pass": count, "fail": 0, "cancelled": 0, "skipped": 0, "todo": 0}
    if diagnostics or pending is not None or plan != count or counters != expected:
        raise ValueError("TAP plan, pass records and clean summary must agree")
    return cases


def identity_digest(cases: Identities) -> str:
    """Ignore execution order, duration and machine-specific metadata."""
    canonical = json.dumps(sorted(cases), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_report(kind: str, text: str, expected: int, identity_sha256: str | None = None) -> int:
    cases = {"junit": junit_cases, "tap": tap_cases}[kind](text)
    count = len(cases)
    if expected < 1:
        raise ValueError("expected test count must be positive")
    if count != expected:
        raise ValueError(f"{kind}: {count} passed, expected exactly {expected}")
    digest = identity_digest(cases)
    if identity_sha256 is not None and digest != identity_sha256:
        raise ValueError(f"{kind}: test identities changed, observed SHA-256 {digest}")
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("junit", "tap"))
    parser.add_argument("report", type=Path)
    parser.add_argument("--expected", required=True, type=int)
    parser.add_argument("--identity-sha256", required=True, help="SHA-256 of the sorted test identities")
    args = parser.parse_args()
    try:
        count = check_report(args.kind, args.report.read_text(encoding="utf-8"), args.expected, args.identity_sha256)
    except (OSError, ValueError, ET.ParseError) as exc:
        parser.exit(1, f"{args.kind} verification failed: {exc}\n")
    print(f"{args.kind}: {count} unique passed, 0 failed, 0 errors, 0 skipped (identity set verified)")


if __name__ == "__main__":
    main()
