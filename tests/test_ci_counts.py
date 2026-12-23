"""Exercise the report contracts without starting Orca or touching host state."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.check_test_counts import check_report, identity_digest


def junit(count: int) -> str:
    cases = "".join(f'<testcase classname="suite" name="case_{i}"/>' for i in range(count))
    return (f'<testsuites><testsuite tests="{count}" errors="0" failures="0" skipped="0">'
            f'{cases}</testsuite></testsuites>')


def tap(count: int) -> str:
    lines = ["TAP version 13"]
    for i in range(1, count + 1):
        lines += [f"# Subtest: case {i}", f"ok {i} - case {i}", "  ---", "  duration_ms: 1", "  ..."]
    lines += [f"1..{count}", f"# tests {count}", "# suites 0", f"# pass {count}", "# fail 0",
              "# cancelled 0", "# skipped 0", "# todo 0", "# duration_ms 2", "1 test file(s) passed (node)."]
    return "\n".join(lines)


class CiCountsTests(unittest.TestCase):
    def test_exact_counts_reject_empty_reports_and_changes_in_either_direction(self):
        for kind, build, expected in (("junit", junit, 139), ("tap", tap, 35)):
            self.assertEqual(check_report(kind, build(expected), expected), expected)
            for count in (0, expected - 1, expected + 1):
                with self.subTest(kind=kind, count=count), self.assertRaises(ValueError):
                    check_report(kind, build(count), expected)
            with self.assertRaises(ValueError):
                check_report(kind, build(0), 0)

    def test_junit_requires_distinct_class_and_name_pairs(self):
        clean = junit(2)
        for old, new in (("case_1", "case_0"), ("case_1", "  case_0  "), ("case_1", " "),
                         ('classname="suite"', ''), ('classname="suite"', 'classname=" "')):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                check_report("junit", clean.replace(old, new, 1), 2)
        different = clean.replace("case_1", "case_0").replace('classname="suite"', 'classname="other"', 1)
        self.assertEqual(check_report("junit", different, 2), 2)

    def test_junit_rejects_non_passing_attributes_on_cases_suites_and_aggregates(self):
        clean = junit(2)
        for tag in ("testsuites", "testsuite ", "testcase"):
            for attr in ('status="skipped"', 'result="failed"', 'disabled="1"', 'disabled="true"',
                         'outcome="error"', 'Status=" NOTRUN "', 'ignored="1"', 'skip="true"'):
                with self.subTest(tag=tag, attr=attr), self.assertRaises(ValueError):
                    check_report("junit", clean.replace("<" + tag, f"<{tag} {attr} ", 1), 2)
        passed = clean.replace("<testcase ", '<testcase status="run" result="passed" disabled="0" ')
        self.assertEqual(check_report("junit", passed, 2), 2)

    def test_tap_rejects_duplicate_empty_and_inconsistent_identities(self):
        clean = tap(2)
        for bad in (clean.replace("case 2", "case 1"), clean.replace("case 2", "  case 1 "),
                    clean.replace("case 2", "  "), clean.replace("ok 2 - case 2", "ok 2 - case 1"),
                    clean.replace("1..2", "# Subtest: missing\n1..2"),
                    clean.replace("  duration_ms: 1", "  not ok 3 - nested")):
            with self.assertRaises(ValueError):
                check_report("tap", bad, 2)

    def test_node_22_and_26_tap_allow_loader_warnings_but_require_passing_records(self):
        body = tap(2).replace("  ...", "  type: 'test'\n  ...")
        warning = ("# (node:42) [DEP0205] DeprecationWarning: loader API changed\n"
                   "# (Use `node --trace-deprecation ...` to show where the warning was created)\n")
        for text in (body, body.replace("# Subtest:", warning + "# Subtest:", 1)):
            self.assertEqual(check_report("tap", text, 2), 2)
            with self.assertRaises(ValueError):
                check_report("tap", text.replace("ok 1 -", "not ok 1 -"), 2)
        for bad in (warning, "✔ case 1", body.replace("  ...", "", 1), body.replace("  ...", "  type: 'suite'\n  ...", 1)):
            with self.assertRaises(ValueError):
                check_report("tap", bad, 2)

    def test_reviewed_identities_ignore_order_but_detect_same_count_replacements(self):
        for kind, clean, keys in (("junit", junit(2), {("suite", "case_0"), ("suite", "case_1")}),
                                  ("tap", tap(2), {("case 1",), ("case 2",)})):
            digest = identity_digest(keys)
            first, second = sorted(key[-1] for key in keys)
            swapped = clean.replace(first, "temp").replace(second, first).replace("temp", second)
            self.assertEqual(check_report(kind, clean, 2, digest), 2)
            self.assertEqual(check_report(kind, swapped, 2, digest), 2)
            with self.assertRaisesRegex(ValueError, "identities changed"):
                check_report(kind, clean.replace(first, "replacement"), 2, digest)

    def test_junit_checks_suite_counts_and_individual_outcomes(self):
        clean = junit(135)
        for status, field in (("failure", "failures"), ("error", "errors"), ("skipped", "skipped")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_report("junit", clean.replace(f'{field}="0"', f'{field}="1"'), 135)
            with self.subTest(case=status), self.assertRaises(ValueError):
                check_report("junit", clean.replace("/>", f"><{status}/></testcase>", 1), 135)
        for bad in (clean.replace('errors="0"', ''), clean.replace('tests="135"', 'tests="136"'),
                    clean.replace("<testsuites>", '<testsuites skipped="1">'),
                    clean.replace("/>", "><system-out><testcase/></system-out></testcase>", 1),
                    junit(0).replace('tests="0"', 'tests="135"')):
            with self.assertRaises(ValueError):
                check_report("junit", bad, 135)

    def test_tap_checks_all_counters_and_requires_real_results(self):
        clean = tap(35)
        for counter in ("fail", "skipped", "cancelled", "todo", "suites"):
            with self.subTest(counter=counter), self.assertRaises(ValueError):
                check_report("tap", clean.replace(f"# {counter} 0", f"# {counter} 1"), 35)
        for old, new in (("# fail 0", ""), ("# tests 35", "# tests 36"), ("# pass 35", "# pass 36"),
                         ("1..35", "1..36"), ("1..35", ""), ("ok 2 -", "ok 1 -"), ("ok 1 -", "not ok 1 -"),
                         ("ok 1 -", "ok 1 - # SKIP"), ("ok 1 -", "ok 1 - # TODO"),
                         ("ok 1 -", "Bail out!"), ("ok 1 -", "    not ok 1 -")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                check_report("tap", clean.replace(old, new, 1), 35)
        for bad in ("1 test file(s) passed (node).", clean + "\n# pass 35", clean + "\n# errors 1",
                    "TAP version 13\n" + clean[clean.index("1..35"):]):
            with self.assertRaises(ValueError):
                check_report("tap", bad, 35)

    def test_node_spec_reporter_supports_passing_and_rejects_failures(self):
        spec = "\n".join([
            "(node:42) [DEP0205] DeprecationWarning: `module.register()` is deprecated.",
            "(Use `node --trace-deprecation ...` to show where the warning was created)",
            "✔ case 1 (1.25ms)",
            "✔ case 2 (0.75ms)",
            "ℹ tests 2",
            "ℹ suites 0",
            "ℹ pass 2",
            "ℹ fail 0",
            "ℹ cancelled 0",
            "ℹ skipped 0",
            "ℹ todo 0",
            "ℹ duration_ms 5.5",
            "1 test file(s) passed (node).",
        ])
        digest = identity_digest({("case 1",), ("case 2",)})
        self.assertEqual(check_report("tap", spec, 2, digest), 2)
        for bad in (
            spec.replace("✔ case 2 (0.75ms)", "✖ case 2 (0.75ms)"),
            spec.replace("ℹ fail 0", "ℹ fail 1"),
            spec.replace("ℹ skipped 0", "ℹ skipped 1"),
            spec.replace("ℹ pass 2", "ℹ pass 1"),
            spec.replace("✔ case 2 (0.75ms)", "✔ case 1 (0.75ms)"),
            spec + "\n✔ case 3 (0.5ms)",
        ):
            with self.assertRaises(ValueError):
                check_report("tap", bad, 2, digest)

    def test_cli_fails_on_missing_empty_or_truncated_reports(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "check_test_counts.py"
        with tempfile.TemporaryDirectory() as td:
            for kind, broken in (("junit", "<testsuites>"), ("tap", "TAP version 13\nok 1 - sample")):
                path = Path(td) / kind
                for data in (None, "", broken):
                    if data is not None:
                        path.write_text(data, encoding="utf-8")
                    result = subprocess.run([sys.executable, str(script), kind, str(path), "--expected", "1",
                                             "--identity-sha256", "0" * 64],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("verification failed", result.stderr)
