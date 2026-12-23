import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_spec = importlib.util.spec_from_file_location("auto_slim", Path(__file__).parents[1] / "skills/orca-doctor/scripts/auto_slim.py")
auto_slim = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(auto_slim)


def old(path, seconds=3 * 86400):
    t = time.time() - seconds
    os.utime(path, (t, t))


class AutoSlimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {
            "ORCA_DOCTOR_HOME": str(self.home),
            "ORCA_DOCTOR_AUTO_SLIM_CONFIG": str(self.home / "cfg.json"),
            "ORCA_DOCTOR_AUTO_SLIM_LEDGER": str(self.home / "ledger.jsonl"),
            "ORCA_DOCTOR_ACTIVE_WORKTREES": "",
            "ORCA_DOCTOR_OPEN_PATHS": "",
            "ORCA_DOCTOR_LSOF_OUTPUT": f"n{self.home}/Library/Caches/ms-playwright/open\n",
            "ORCA_DOCTOR_NOW_MS": str(int(time.time() * 1000)),
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_worktree_idle_and_protected(self):
        wt = self.home / "orca/workspaces/repo/wt"
        (wt / "target").mkdir(parents=True)
        (wt / "target/a").write_bytes(b"x" * 9)
        for name in ("dist", "out", "build", ".git"):
            (wt / name).mkdir(); (wt / name / "source").write_text("keep")
        old(wt)
        old(wt / "target")
        old(wt / ".git")
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_OPEN_PATHS": str(wt)}):
            self.assertFalse(auto_slim._candidate_worktree_cache(time.time(), 1, [wt], set(), True, False, None))
        with mock.patch.object(auto_slim, "_collect_lsof", return_value=([], True)), mock.patch.object(auto_slim, "_active_worktrees", return_value=(set(), True)):
            result = auto_slim.run_auto_slim(apply=True, min_free_gib=999, min_reclaim_gib=0)
        self.assertFalse((wt / "target").exists())
        self.assertTrue((wt / "dist").exists() and (wt / ".git").exists())
        self.assertGreaterEqual(result["reclaimedBytes"], 9)

    def test_hf_nested_blobs_and_playwright_n_minus_one(self):
        blobs = self.home / ".cache/huggingface/hub/blobs/aa/bb"
        blobs.mkdir(parents=True)
        keep, orphan = blobs / "keep", blobs / "orphan"
        keep.write_bytes(b"keep"); orphan.write_bytes(b"orphan"); old(keep, 3 * 86400); old(orphan, 3 * 86400)
        incomplete = blobs / "download.incomplete"; incomplete.write_bytes(b"x"); old(incomplete, 3 * 86400)
        fresh = blobs / "fresh"; fresh.write_bytes(b"x")
        snap = self.home / ".cache/huggingface/hub/models--x/snapshots/1"
        snap.mkdir(parents=True); (snap / "link").symlink_to(keep)
        nested = self.home / ".cache/huggingface/hub/models--x/blobs/cc"
        nested.mkdir(parents=True); nested_blob = nested / "nested"; nested_blob.write_bytes(b"nested"); old(nested_blob, 3 * 86400)
        pw = self.home / "Library/Caches/ms-playwright"
        (pw / "chromium-1255").mkdir(parents=True); (pw / "chromium-1259").mkdir()
        (pw / "chromium-1255/a").write_bytes(b"old"); old(pw / "chromium-1255/a"); old(pw / "chromium-1255")
        with mock.patch.object(auto_slim, "_active_worktrees", return_value=(set(), True)):
            result = auto_slim.run_auto_slim(apply=True, min_free_gib=999, min_reclaim_gib=0)
        paths = {x["path"] for x in result["applied"]}
        self.assertIn(str(orphan), paths); self.assertIn(str(nested_blob), paths)
        self.assertNotIn(str(incomplete), paths); self.assertNotIn(str(fresh), paths)
        self.assertTrue(keep.exists()); self.assertFalse((pw / "chromium-1255").exists())

    def test_playwright_recent_access_and_kv_open_guard(self):
        pw = self.home / "Library/Caches/ms-playwright"
        oldv, newv = pw / "firefox-1", pw / "firefox-2"
        oldv.mkdir(parents=True); newv.mkdir(); oldv.joinpath("x").write_bytes(b"x"); old(oldv); os.utime(oldv, None)
        kv = self.home / ".mlx-serve/kv-cache/hash"
        kv.mkdir(parents=True); kv.joinpath("x").write_bytes(b"x"); old(kv, 8 * 86400)
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_OPEN_PATHS": str(kv)}), mock.patch.object(auto_slim, "_active_worktrees", return_value=(set(), True)):
            auto_slim.run_auto_slim(apply=True, min_free_gib=999, min_reclaim_gib=0)
        self.assertTrue(oldv.exists() and kv.exists())

    def test_disabled_ledger_atomic_and_yellow_model_never_applied(self):
        (self.home / "cfg.json").write_text(json.dumps({"enabled": False}))
        out = auto_slim.run_auto_slim(apply=True, min_free_gib=0, min_reclaim_gib=0)
        self.assertTrue(out["skipped"]); self.assertIn("disabled", out["message"])
        ledger = self.home / "ledger.jsonl"; ledger.write_text("\n".join("{}" for _ in range(120)))
        auto_slim._write_ledger({"timestamp": "x", "reclaimedBytes": 1, "partial": False})
        self.assertEqual(len(ledger.read_text().splitlines()), 100)
        model = self.home / ".mlx-serve/models/large"; model.mkdir(parents=True); model.joinpath("weights").write_bytes(b"x"); old(model, 15 * 86400)
        with mock.patch.object(auto_slim, "_physical_size", return_value=2 * 1024**3), mock.patch.dict(os.environ, {"ORCA_DOCTOR_AUTO_SLIM_CONFIG": str(self.home / "enabled.json")}):
            out = auto_slim.run_auto_slim(apply=True, min_free_gib=999, min_reclaim_gib=0)
        self.assertTrue(model.exists()); self.assertTrue(out["warnings"])

    def test_lsof_and_orca_fail_closed(self):
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_LSOF_OUTPUT": ""}), mock.patch.object(auto_slim.subprocess, "run", side_effect=subprocess.TimeoutExpired("lsof", 4)), mock.patch.object(auto_slim, "_active_worktrees", return_value=(set(), False)):
            out = auto_slim.run_auto_slim(apply=True, min_free_gib=0, min_reclaim_gib=0)
        self.assertTrue(out["skipped"]); self.assertFalse(out["lsofOk"])
        target = self.home / "Library/Caches/ms-playwright/chromium-1"; target.mkdir(parents=True)
        wt = self.home / "orca/workspaces/repo/wt/target"; wt.mkdir(parents=True); wt.joinpath("x").write_bytes(b"x"); old(wt); old(wt.parent)
        with mock.patch.object(auto_slim, "_collect_lsof", return_value=([Path("/safe")], True)), mock.patch.object(auto_slim, "_active_worktrees", return_value=(set(), False)):
            out = auto_slim.run_auto_slim(apply=True, min_free_gib=0, min_reclaim_gib=0)
        self.assertTrue(wt.exists())

    def test_lsof_nP_filters_top_level_and_is_open_is_one_way(self):
        allowed = self.home / "Library/Caches/ms-playwright/chromium-1"
        payload = f"p1\nn/Users\nn/Users/alice\nn{allowed}\nn{allowed}/chrome\n"
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_LSOF_OUTPUT": ""}), mock.patch.object(auto_slim.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=payload)) as run:
            paths, ok = auto_slim._collect_lsof()
        self.assertTrue(ok); self.assertEqual(paths, [allowed.resolve(), (allowed / "chrome").resolve()])
        self.assertEqual(run.call_args.args[0], [auto_slim.LSOF_PATH, "-nP", "-Fn"])
        self.assertTrue(auto_slim._is_open(allowed, paths)); self.assertFalse(auto_slim._is_open(allowed / "chrome", [allowed]))
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_LSOF_OUTPUT": "p1\nn/Users\n"}):
            paths, ok = auto_slim._collect_lsof()
        self.assertTrue(ok); self.assertEqual(paths, [])

    def test_active_worktrees_envelope_and_truncated_fail_closed(self):
        row = {"worktreeId": "repo::/tmp/active", "address": "repo::/tmp/active"}
        envelope = {"id": "x", "ok": True, "result": {"worktrees": [row], "truncated": False}}
        with mock.patch.object(auto_slim, "_orca_candidates", return_value=["/bin/orca"]), mock.patch.object(auto_slim.os.path, "isfile", return_value=True), mock.patch.object(auto_slim.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=json.dumps(envelope))):
            active, ok = auto_slim._active_worktrees()
        self.assertTrue(ok); self.assertIn(Path("/tmp/active").resolve(), active)
        envelope["result"]["truncated"] = True
        with mock.patch.object(auto_slim, "_orca_candidates", return_value=["/bin/orca"]), mock.patch.object(auto_slim.os.path, "isfile", return_value=True), mock.patch.object(auto_slim.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=json.dumps(envelope))):
            active, ok = auto_slim._active_worktrees()
        self.assertFalse(ok); self.assertFalse(active)

    def test_gitfile_idle_checks_real_gitdir_and_remove_boundaries(self):
        wt = self.home / "orca/workspaces/repo/wt"; cache = wt / "target"; cache.mkdir(parents=True); cache.joinpath("x").write_bytes(b"x")
        real_git = self.home / "gitdir"; real_git.mkdir(); (real_git / "index").write_text("new"); (real_git / "HEAD").write_text("new")
        (wt / ".git").write_text(f"gitdir: {real_git}\n"); old(wt); old(cache); old(wt / ".git")
        self.assertFalse(auto_slim._worktree_idle(wt, cache, time.time(), 48 * 3600, None))
        with self.assertRaises(ValueError): auto_slim._remove(wt)
        with self.assertRaises(ValueError): auto_slim._remove(wt / "dist")
        shallow = self.home / "orca/workspaces/repo/target"; shallow.mkdir(parents=True)
        with self.assertRaises(ValueError): auto_slim._remove(shallow)

    def test_time_budget_partial_and_precheck_dry_run_fleet_signal(self):
        items = [{"kind": "cache", "path": str(self.home / f"x{i}"), "bytes": 1} for i in range(3)]
        for item in items: Path(item["path"]).write_bytes(b"x")
        with mock.patch.object(auto_slim, "_candidate_worktree_cache", return_value=items), mock.patch.object(auto_slim, "_playwright_candidates", return_value=[]), mock.patch.object(auto_slim, "_hf_candidates", return_value=[]), mock.patch.object(auto_slim, "_kv_candidates", return_value=[]), mock.patch.object(auto_slim, "_yellow_models", return_value=[]), mock.patch.object(auto_slim.time, "monotonic", side_effect=[100.0, 101.0]):
            out = auto_slim.run_auto_slim(apply=True, min_free_gib=0, min_reclaim_gib=0, time_budget_sec=.1)
        self.assertTrue(out["partial"]); self.assertEqual(out["reclaimedBytes"], 0)
        script = Path(__file__).parents[1] / "scripts/orca-doctor-precheck.py"
        spec = importlib.util.spec_from_file_location("orca_precheck", script); mod = importlib.util.module_from_spec(spec); assert spec.loader is not None; spec.loader.exec_module(mod)
        calls = []
        with mock.patch.object(mod, "run_auto_slim", side_effect=lambda **kw: calls.append(kw) or {"enabled": True, "triggered": True}), mock.patch.object(mod, "run_doctor_audit", return_value={"findings": [], "telemetry": {"optimizer": {}}, "vitals": {"mac": {}}}), mock.patch.object(mod, "run_fleet_lint", return_value=["lint-error"]), mock.patch.object(sys, "argv", [str(script), "--dry-run"]), contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(mod.main(), 0)
        payload = json.loads(stream.getvalue()); self.assertEqual(payload["sig"]["fl"], ["lint-error"]); self.assertTrue(payload["autoSlimPreview"]); self.assertFalse(calls[0]["apply"])

    def test_release_runtime_contains_auto_slim(self):
        from scripts.release_pipeline import collect_runtime_files
        self.assertIn("skills/orca-doctor/scripts/auto_slim.py", collect_runtime_files(Path(__file__).parents[1]))

    def test_precheck_non_dry_uses_one_eight_second_apply_call(self):
        script = Path(__file__).parents[1] / "scripts/orca-doctor-precheck.py"
        spec = importlib.util.spec_from_file_location("orca_precheck_non_dry", script); mod = importlib.util.module_from_spec(spec); assert spec.loader is not None; spec.loader.exec_module(mod)
        calls = []
        with mock.patch.object(mod, "run_auto_slim", side_effect=lambda **kw: calls.append(kw) or {"ok": True}), mock.patch.object(mod, "run_doctor_audit", return_value={"findings": [], "telemetry": {"optimizer": {}}, "vitals": {"mac": {}}}), mock.patch.object(mod, "run_fleet_lint", return_value=[]), mock.patch.object(sys, "argv", [str(script)]), mock.patch.object(mod.pathlib.Path, "home", return_value=self.home):
            self.assertEqual(mod.main(), 1)
        self.assertEqual(len(calls), 1); self.assertTrue(calls[0]["apply"]); self.assertEqual(calls[0]["timeout"], 11)


if __name__ == "__main__":
    unittest.main()
