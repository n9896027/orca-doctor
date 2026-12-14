#!/usr/bin/env python3
"""v1.7 read-only squash reclaim and exclusive build-cache accounting."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "skills" / "orca-doctor" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import orca_doctor_cli as cli  # noqa: E402

PANEL_JS = Path(__file__).resolve().parents[1] / "panel" / "doctor.js"

_PANEL_PROBE = r"""
'use strict'
const fs = require('node:fs')
const vm = require('node:vm')
const doctorPath = process.argv[2]
const source = fs.readFileSync(doctorPath, 'utf8')
const els = {}
function makeEl() {
  return {
    hidden: false,
    open: false,
    innerHTML: '',
    textContent: '',
    className: '',
    dataset: {},
    style: {},
    classList: { contains() { return false }, toggle() {}, add() {}, remove() {} },
    addEventListener() {},
    removeEventListener() {},
    querySelectorAll() { return [] },
    closest() { return null },
    setAttribute() {},
    getAttribute(name) { return this.dataset[name] || '' },
  }
}
const documentElement = makeEl()
const sandbox = {
  els,
  document: {
    documentElement,
    visibilityState: 'visible',
    getElementById(id) {
      if (!els[id]) els[id] = makeEl()
      return els[id]
    },
    addEventListener() {},
    removeEventListener() {},
    querySelectorAll() { return [] },
  },
  navigator: { language: 'en-US' },
  localStorage: { getItem() { return null }, setItem() {}, removeItem() {} },
  console,
  setInterval() { return 0 },
  clearInterval() {},
  setTimeout() { return 0 },
  clearTimeout() {},
}
sandbox.globalThis = sandbox
vm.createContext(sandbox)
vm.runInContext(source, sandbox, { filename: doctorPath })
const snap = {
  language: 'en',
  telemetry: {
    worktreeHygiene: {
      readOnly: true,
      deletesFiles: false,
      writesSqlite: false,
      squashReclaimable: [{
        worktreeId: 'wt_feature',
        name: 'feature',
        mergeKind: 'squash',
        command: 'orca worktree rm --worktree wt_feature --delete-branch',
      }, {
        worktreeId: 'old',
        name: 'old',
        mergeKind: 'squash',
        command: 'orca worktree rm old --delete-branch',
      }, {
        worktreeId: 'bad',
        name: 'bad',
        mergeKind: 'squash',
        command: 'orca worktree rm --worktree bad --delete-branch --force',
      }],
      exclusiveBuildCache: {
        totalExclusiveBytes: 16,
        truncated: true,
        items: [
          { kind: 'node_modules', worktreeName: 'feature', exclusiveBytes: 7, path: '/tmp/example/node_modules' },
          { kind: 'node_modules', worktreeName: '<b>other</b>', exclusiveBytes: 9, path: '/tmp/other/node_modules' },
        ],
        cleanNest: { site: 'https://cleannest.si', deletesFiles: false, guidance: 'review only' },
      },
    },
  },
}
sandbox.renderWorktreeHygiene(snap)
const body = els.worktreeHygieneBody.innerHTML
const hidden = els.worktreeHygieneDetails.hidden
sandbox.renderWorktreeHygiene({ telemetry: { worktreeHygiene: { squashReclaimable: [], exclusiveBuildCache: { totalExclusiveBytes: 0, items: [] } } } })
process.stdout.write(JSON.stringify({
  html: body,
  hidden,
  emptyHidden: els.worktreeHygieneDetails.hidden,
  emptyHtml: els.worktreeHygieneBody.innerHTML,
}))
"""


def _paths(root: Path) -> cli.DoctorPaths:
    return cli.DoctorPaths(
        orca_bin="/nonexistent-orca-bin",
        cleannest_bin="/nonexistent-cleannest-bin",
        orca_support_dir=root,
        orca_bots_dir=root / "bots",
        codex_config_path=root / "missing.toml",
        cleannest_metrics_db=root / "missing.sqlite3",
    )


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_feature_repo(root: Path) -> tuple[Path, str, str]:
    repo = root / "child"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True, text=True)
    _git(repo, "config", "user.email", "doctor-test@example.com")
    _git(repo, "config", "user.name", "Doctor Test")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-qm", "base")
    trunk = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "README.md").write_text("feature\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "feature")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    return repo, head, trunk


def _entry(repo: Path, **overrides: object) -> dict:
    base: dict = {
        "path": str(repo),
        "worktreeId": "wt_feature",
        "worktreeName": "feature",
        "isMainWorktree": False,
        "isMain": False,
        "live": 0,
        "liveTerminalCount": 0,
        "prMerged": True,
        "linkedPR": {"merged": True, "state": "merged", "number": 12},
        "baseBranch": "main",
    }
    base.update(overrides)
    return base


def _git_subcommand(cmd: list[str]) -> str:
    if not cmd or cmd[0] != "git":
        return cmd[0] if cmd else ""
    index = 1
    while index < len(cmd):
        token = cmd[index]
        if token == "-C":
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token
    return ""


class V170SquashCacheTests(unittest.TestCase):
    def test_inode_dedupe_and_hardlink_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work_a = root / "a"
            work_b = root / "b"
            work_c = root / "c"
            outside = root / "outside.bin"
            for path in (work_a, work_b, work_c):
                path.mkdir()
            (work_a / "node_modules").mkdir()
            (work_b / "node_modules").mkdir()
            (work_c / "dist").mkdir()
            shared = work_a / "node_modules" / "shared.dat"
            shared.write_bytes(b"x" * 10)
            os.link(shared, work_b / "node_modules" / "shared.dat")
            (work_b / "node_modules" / "unique.dat").write_bytes(b"y" * 7)
            (work_c / "dist" / "solo.dat").write_bytes(b"z" * 4)
            outside.write_bytes(b"q" * 100)
            (work_b / "node_modules" / "escape").symlink_to(outside)

            targets = [
                {"path": str(work_a), "worktreeId": "a"},
                {"path": str(work_b), "worktreeId": "b"},
                {"path": str(work_b), "worktreeId": "b"},
                {"path": str(work_c), "worktreeId": "c"},
                {"path": str(work_c), "worktreeId": "c"},
            ]
            with mock.patch.object(cli.sqlite3, "connect", side_effect=AssertionError("sqlite")), mock.patch.object(
                cli, "_run_cmd", side_effect=AssertionError("subprocess")
            ):
                got = cli._scan_exclusive_build_caches(targets)

            # 10-byte hardlink is excluded, the 7-byte and 4-byte files are counted once,
            # and the symlink to the 100-byte file is not followed.
            self.assertEqual(got["totalExclusiveBytes"], 11)
            self.assertEqual(sum(item["exclusiveBytes"] for item in got["items"]), 11)
            self.assertEqual(sum(item["fileCount"] for item in got["items"]), 2)
            self.assertFalse(got["truncated"])
            self.assertFalse(got["deletesFiles"])
            self.assertEqual(got["cleanNest"]["site"], "https://cleannest.si")
            self.assertFalse(got["cleanNest"]["deletesFiles"])
            self.assertNotIn("--force", json.dumps(got))

    def test_squash_merge_fail_closed_and_command_never_writes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, head, trunk = _init_feature_repo(root)
            self.assertNotEqual(head, trunk)
            ancestor = subprocess.run(
                ["git", "-C", str(repo), "merge-base", "--is-ancestor", "HEAD", "main"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(ancestor.returncode, 1)
            paths = _paths(root)
            entry = _entry(repo)
            calls: list[list[str]] = []
            real_run = cli._run_cmd

            def _wrap(cmd: list[str], timeout: float = 10) -> tuple[int, str, str]:
                calls.append(list(cmd))
                return real_run(cmd, timeout=timeout)

            index = repo / ".git" / "index"
            before_index = index.read_bytes()
            before_files = sorted(str(p.relative_to(repo)) for p in repo.rglob("*"))
            with mock.patch.object(cli.sqlite3, "connect", side_effect=AssertionError("sqlite")), mock.patch.object(
                cli, "_run_cmd", side_effect=_wrap
            ):
                rows = cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]})
            self.assertEqual(index.read_bytes(), before_index)
            self.assertEqual(sorted(str(p.relative_to(repo)) for p in repo.rglob("*")), before_files)

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mergeKind"], "squash")
            self.assertNotEqual(rows[0]["headSha"], rows[0]["trunkSha"])
            self.assertEqual(rows[0]["headSha"], head.lower())
            self.assertEqual(rows[0]["trunkSha"], trunk.lower())
            command = rows[0]["command"]
            self.assertEqual(
                shlex_command(command),
                ["orca", "worktree", "rm", "--worktree", "wt_feature", "--delete-branch"],
            )
            self.assertNotIn("--force", command)
            self.assertNotIn("--force", json.dumps(rows))
            for cmd in calls:
                self.assertEqual(cmd[0], "git")
                self.assertIn(_git_subcommand(cmd), {"status", "rev-parse", "merge-base"})
                self.assertNotIn("worktree", cmd)
                self.assertNotIn("--force", cmd)

            (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
            self.assertEqual(cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]}), [])
            (repo / "untracked.txt").unlink()

            (repo / "README.md").write_text("uncommitted\n", encoding="utf-8")
            self.assertEqual(cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]}), [])
            (repo / "README.md").write_text("feature\n", encoding="utf-8")
            self.assertEqual(len(cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]})), 1)

            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, live=2, liveTerminalCount=2)]}),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, liveTerminalCount=1)]}),
                [],
            )
            missing_live = _entry(repo)
            missing_live.pop("live")
            missing_live.pop("liveTerminalCount")
            self.assertEqual(cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [missing_live]}), [])
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, isMainWorktree=True)]}),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, isMain=True)]}),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(
                    paths, {"worktrees": [_entry(repo, prMerged=False, linkedPR={"merged": False, "state": "open"})]}
                ),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, worktreeId="wt --force")]}),
                [],
            )

            _git(repo, "checkout", "-q", "main")
            self.assertEqual(cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]}), [])

    def test_audit_reports_hygiene_without_force_or_auto_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, _head, _trunk = _init_feature_repo(root)
            entry = _entry(repo)

            def fake_orca(_paths: cli.DoctorPaths, args: list[str], timeout: float = 12):
                if args[:3] == ["worktree", "ps", "--since"]:
                    return True, {"worktrees": [entry]}, ""
                return False, None, "skipped"

            paths = _paths(root)
            with mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca):
                snap = cli.run_audit(paths, lang="en", include_fleet=False)

            report = snap["telemetry"]["worktreeHygiene"]
            self.assertTrue(report["readOnly"])
            self.assertFalse(report["deletesFiles"])
            self.assertFalse(report["writesSqlite"])
            self.assertEqual(len(report["squashReclaimable"]), 1)
            self.assertEqual(report["squashReclaimable"][0]["mergeKind"], "squash")
            command = report["squashReclaimable"][0]["command"]
            self.assertEqual(
                shlex_command(command),
                ["orca", "worktree", "rm", "--worktree", "wt_feature", "--delete-branch"],
            )
            self.assertNotIn("--force", json.dumps(report))
            finding = next(item for item in snap["findings"] if item["id"] == "squash-merged-idle-worktrees")
            self.assertFalse(finding["fixable"])
            self.assertIsNone(finding["fixAction"])
            self.assertEqual(finding["copyCommands"][0]["text"], command)
            self.assertNotIn("--force", json.dumps(finding))
            actions = json.dumps(snap["telemetry"]["optimizer"]["autoActions"])
            self.assertNotIn("worktree rm", actions)
            self.assertNotIn("--force", actions)
            self.assertEqual(len(snap["dimensions"]), 7)

    def test_panel_renders_read_only_reclaim_and_cleannest_guide(self) -> None:
        self.assertTrue(PANEL_JS.is_file())
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required to execute panel/doctor.js")
        with tempfile.TemporaryDirectory() as td:
            probe = Path(td) / "probe.cjs"
            probe.write_text(_PANEL_PROBE, encoding="utf-8")
            proc = subprocess.run([node, str(probe), str(PANEL_JS)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        html = report["html"]
        self.assertFalse(report["hidden"])
        self.assertIn("orca worktree rm --worktree wt_feature --delete-branch", html)
        self.assertNotIn("orca worktree rm old --delete-branch", html)
        self.assertIn("https://cleannest.si", html)
        self.assertIn("squash", html)
        self.assertIn("feature/node_modules", html)
        self.assertIn("&lt;b&gt;other&lt;/b&gt;/node_modules", html)
        self.assertNotIn("<b>other</b>", html)
        self.assertIn("7 B", html)
        self.assertIn("This pass counted only part of the cache, so the size can be low.", html)
        self.assertNotIn("--force", html)
        self.assertNotIn("git worktree remove", html)
        self.assertTrue(report["emptyHidden"])
        self.assertEqual(report["emptyHtml"], "")

    def test_reclaim_command_rejects_current_and_active(self) -> None:
        self.assertEqual(
            cli._reclaim_command("wt_feature"),
            "orca worktree rm --worktree wt_feature --delete-branch",
        )
        self.assertEqual(
            shlex_command(cli._reclaim_command("wt_feature") or ""),
            ["orca", "worktree", "rm", "--worktree", "wt_feature", "--delete-branch"],
        )
        for selector in ("current", "active", "Current", "ACTIVE", " current "):
            self.assertIsNone(cli._reclaim_command(selector))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, _head, _trunk = _init_feature_repo(root)
            paths = _paths(root)
            for selector in ("current", "active"):
                self.assertEqual(
                    cli._collect_squash_reclaimable_worktrees(
                        paths, {"worktrees": [_entry(repo, worktreeId=selector)]}
                    ),
                    [],
                )

    def test_live_protocol_and_unpushed_head_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, head, trunk = _init_feature_repo(root)
            paths = _paths(root)

            def collect(entry: dict) -> list[dict]:
                return cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [entry]})

            _git(repo, "checkout", "-q", "main")
            (repo / "remote-only.txt").write_text("remote\n", encoding="utf-8")
            _git(repo, "add", "remote-only.txt")
            _git(repo, "commit", "-qm", "origin main")
            origin_main = _git(repo, "rev-parse", "HEAD").stdout.strip()
            _git(repo, "update-ref", "refs/remotes/origin/main", origin_main)
            _git(repo, "reset", "--hard", trunk)
            _git(repo, "checkout", "-q", "feature")

            rows = collect(_entry(repo, headSha=head.upper(), workspaceStatus="in-progress"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["trunkSha"], origin_main.lower())
            self.assertNotEqual(rows[0]["trunkSha"], trunk.lower())
            self.assertEqual(rows[0]["command"].split(), ["orca", "worktree", "rm", "--worktree", "wt_feature", "--delete-branch"])

            idle = _entry(
                repo,
                workspaceStatus="in-progress",
                hasAttachedPty=False,
                unverifiableTerminalCount=0,
                terminalVerdict=" None ",
                headRefOid=head[:12],
            )
            self.assertEqual(len(collect(idle)), 1)

            self.assertEqual(collect(_entry(repo, agents=[{"state": "working"}])), [])
            self.assertEqual(collect(_entry(repo, agents=[{"activity": {"status": "working"}}])), [])
            self.assertEqual(collect(_entry(repo, hasAttachedPty=True)), [])
            self.assertEqual(collect(_entry(repo, unverifiableTerminalCount=1)), [])
            self.assertEqual(collect(_entry(repo, unverifiableTerminalCount=True)), [])
            self.assertEqual(collect(_entry(repo, terminalVerdict="unverifiable")), [])
            self.assertEqual(collect(_entry(repo, sidebarStatus="running")), [])
            self.assertEqual(collect(_entry(repo, defaultBranch=True)), [])
            self.assertEqual(collect(_entry(repo, headSha="deadbeef" * 5)), [])
            mismatch_pr = {"merged": True, "state": "merged", "number": 12, "headRefOid": "cafebabe" * 5}
            self.assertEqual(collect(_entry(repo, linkedPR=mismatch_pr)), [])
            self.assertEqual(collect(_entry(repo, headSha="not-a-sha")), [])

            _git(repo, "update-ref", "refs/remotes/origin/feature", head)
            self.assertEqual(len(collect(_entry(repo))), 1)
            (repo / "README.md").write_text("local only\n", encoding="utf-8")
            _git(repo, "commit", "-qam", "after merge")
            self.assertEqual(collect(_entry(repo)), [])

            new_head = _git(repo, "rev-parse", "HEAD").stdout.strip()
            _git(repo, "update-ref", "refs/remotes/origin/feature", new_head)
            _git(repo, "update-ref", "refs/remotes/origin/feature-merged", head)
            _git(repo, "config", "remote.origin.url", "/nonexistent.git")
            _git(repo, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
            _git(repo, "config", "branch.feature.remote", "origin")
            _git(repo, "config", "branch.feature.merge", "refs/heads/feature-merged")
            self.assertEqual(collect(_entry(repo, headSha=new_head)), [])

    def test_folder_and_home_rows_do_not_crowd_out_children(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, _head, _trunk = _init_feature_repo(root)
            paths = _paths(root)
            fillers: list[dict] = []
            for i in range(40):
                row: dict = {
                    "path": f"/tmp/not-a-child-{i}",
                    "worktreeId": f"filler-{i}",
                    "live": 0,
                    "liveTerminalCount": 0,
                    "prMerged": True,
                    "linkedPR": {"merged": True, "state": "merged"},
                    "baseBranch": "main",
                }
                kind = i % 4
                if kind == 0:
                    row["isMainWorktree"] = True
                    row["path"] = str(repo)
                elif kind == 1:
                    row["workspaceKind"] = "folder-workspace"
                elif kind == 2:
                    row["botHome"] = True
                else:
                    row["worktreeId"] = f"folder:{i}"
                fillers.append(row)
            uuid_name = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee::/repos/child"
            entry = _entry(repo, displayName="Pretty Feature", worktreeName=uuid_name)
            rows = cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [*fillers, entry]})
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Pretty Feature")
            self.assertNotIn("::", rows[0]["name"])

            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(
                    paths, {"worktrees": [_entry(repo, workspaceKind="folder-workspace")]}
                ),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [_entry(repo, botHome=True)]}),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(
                    paths, {"worktrees": [_entry(repo, worktreeId="folder:child")]}
                ),
                [],
            )
            self.assertEqual(
                cli._collect_squash_reclaimable_worktrees(
                    paths, {"worktrees": [_entry(repo, repoId="folder-workspace:child")]}
                ),
                [],
            )
            fallback = _entry(repo, worktreeName=uuid_name, name=uuid_name)
            named = cli._collect_squash_reclaimable_worktrees(paths, {"worktrees": [fallback]})
            self.assertEqual(len(named), 1)
            self.assertEqual(named[0]["name"], repo.name)

    def test_scandir_budget_stops_without_walking_twice(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / "child"
            modules = work / "node_modules"
            modules.mkdir(parents=True)
            (modules / "ok.bin").write_bytes(b"o" * 6)
            secret = modules / ".secrets"
            secret.mkdir()
            (secret / "key.bin").write_bytes(b"s" * 50)
            outside = root / "outside.bin"
            outside.write_bytes(b"q" * 100)
            (modules / "escape").symlink_to(outside)
            shared = modules / "shared.dat"
            shared.write_bytes(b"x" * 10)
            os.link(shared, modules / "shared-link.dat")

            with mock.patch.object(cli.os, "walk", side_effect=AssertionError("walk")):
                got = cli._scan_exclusive_build_caches(
                    [{"path": str(work), "worktreeId": "child", "worktreeName": "Pretty Feature"}]
                )
            self.assertEqual(got["totalExclusiveBytes"], 6)
            self.assertEqual(got["items"][0]["fileCount"], 1)
            self.assertEqual(got["items"][0]["worktreeName"], "Pretty Feature")
            self.assertEqual(got["items"][0]["kind"], "node_modules")
            self.assertFalse(got["truncated"])
            self.assertFalse(got["deletesFiles"])
            self.assertTrue(secret.joinpath("key.bin").is_file())

            sized = root / "sized"
            sized_modules = sized / "node_modules"
            sized_modules.mkdir(parents=True)
            payload = 0
            for i, size in enumerate((1, 2, 4, 8, 16)):
                (sized_modules / f"f{i}.bin").write_bytes(b"z" * size)
                payload += size
            with mock.patch.object(cli, "_CACHE_SCAN_MAX_FILES", 2):
                capped = cli._scan_exclusive_build_caches([{"path": str(sized), "worktreeId": "sized"}])
            self.assertTrue(capped["truncated"])
            self.assertEqual(sum(item["fileCount"] for item in capped["items"]), 2)
            self.assertGreater(capped["totalExclusiveBytes"], 0)
            self.assertLess(capped["totalExclusiveBytes"], payload)
            self.assertFalse(capped["deletesFiles"])

            with mock.patch.object(cli, "_CACHE_SCAN_BUDGET_SECONDS", 0):
                timed = cli._scan_exclusive_build_caches([{"path": str(sized), "worktreeId": "sized"}])
            self.assertTrue(timed["truncated"])
            self.assertEqual(timed["totalExclusiveBytes"], 0)
            self.assertEqual(timed["items"], [])
            self.assertTrue((sized_modules / "f0.bin").is_file())


def shlex_command(command: str) -> list[str]:
    import shlex

    return shlex.split(command)


if __name__ == "__main__":
    unittest.main()
