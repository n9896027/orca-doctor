#!/usr/bin/env python3
"""Combined six-hour Doctor precheck with fail-open Auto-Slim hygiene.

The established JSON signal keys (e/w/a/tun/low/tabs/mac/fl) and mobile-alert
cooldown behavior remain compatible with the host precheck. Auto-Slim is a
strictly additive field and never runs apply in --dry-run mode.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
sys.dont_write_bytecode = True
import time


def _plugin_cli():
    base = pathlib.Path.home() / "Library/Application Support/orca/plugins/local.doctor"
    cur = base / "current"
    fallback = pathlib.Path(__file__).resolve().parents[1] / "skills/orca-doctor/scripts/orca_doctor_cli.py"
    override = os.environ.get("ORCA_DOCTOR_CLI", "").strip()
    if override:
        return pathlib.Path(override).expanduser()
    try:
        cli = (base / cur.read_text(encoding="utf-8").strip() / "skills/orca-doctor/scripts/orca_doctor_cli.py") if cur.is_file() else fallback
    except OSError:
        cli = fallback
    return cli if cli.is_file() else fallback


def run_doctor_audit(timeout=35, quota_ledger=None):
    cli = _plugin_cli()
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if quota_ledger:
        env["ORCA_DOCTOR_QUOTA_LEDGER"] = str(pathlib.Path(quota_ledger).expanduser())
    r = subprocess.run(["python3", "-B", str(cli), "audit", "--lang", "zh", "--json"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout, env=env)
    raw = r.stdout.strip()
    if not raw:
        return None
    return json.loads(raw)


def run_auto_slim(*, apply=False, timeout=8):
    cli = _plugin_cli()
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    cmd = ["python3", "-B", str(cli), "auto-slim", "--apply" if apply else "--dry-run", "--json"]
    if apply:
        cmd.extend(["--skip-yellow", "--time-budget-sec", "8"])
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, env=env)
    raw = r.stdout.strip()
    return json.loads(raw) if raw else {"ok": False, "message": "auto-slim returned no JSON"}


def run_fleet_lint(lint_cmd):
    try:
        r = subprocess.run([lint_cmd, "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        raw = r.stdout.strip()
        if raw:
            ld = json.loads(raw)
            if isinstance(ld, dict):
                return sorted(str(x) for x in (ld.get("errors") or []) if str(x).strip())
        if r.returncode != 0:
            return ["fleet-lint-exec-failed"]
        return []
    except Exception:
        return ["fleet-lint-exec-failed"]


def main():
    parser = argparse.ArgumentParser(description="Combined precheck for Doctor automation")
    parser.add_argument("--dry-run", action="store_true", help="Do not write state or apply cleanup; print JSON diagnostic")
    parser.add_argument("--lint-cmd", default=str(pathlib.Path.home() / ".local/bin/orca-fleet-lint"),
                        help="Path to orca-fleet-lint executable")
    parser.add_argument("--quota-ledger", default=os.environ.get("ORCA_DOCTOR_QUOTA_LEDGER", ""),
                        help="Optional path to external JSON quota ledger (or set ORCA_DOCTOR_QUOTA_LEDGER)")
    args = parser.parse_args()

    # Auto-Slim is deliberately fail-open so alerting still runs if cleanup is slow.
    auto_preview = {}
    try:
        if args.dry_run:
            auto_preview = run_auto_slim(apply=False, timeout=8)
        else:
            # One bounded apply call. The CLI itself checks free-space/reclaim thresholds.
            run_auto_slim(apply=True, timeout=11)
    except Exception:
        auto_preview = {"ok": False, "message": "auto-slim preview failed"}

    try:
        d = run_doctor_audit(timeout=31, quota_ledger=args.quota_ledger or None)
    except Exception:
        return 1
    if not isinstance(d, dict):
        return 1

    fs = d.get("findings") or []
    opt = (d.get("telemetry") or {}).get("optimizer") or {}
    m = opt.get("metrics") or {}
    mac = (d.get("vitals") or {}).get("mac") or {}
    e = sorted(f.get("id", "") for f in fs if f.get("severity") == "error")
    w = sorted(f.get("id", "") for f in fs if f.get("severity") == "warning")
    acts = []
    for x in opt.get("autoActions") or []:
        aid = x.get("id", "")
        if aid in ("sweep_orphan_mcps", "hide_stale_repos") or (aid == "trim_rotated_logs" and float(x.get("reclaimMb") or 0) >= 20) or (aid == "release_settled_workers" and int(x.get("count") or 0) >= 2) or (aid == "run_workspace_cleanup" and (int(x.get("count") or 0) >= 2 or float(x.get("reclaimMb") or 0) >= 50)):
            acts.append(aid)
    acts.sort()
    sc = int(opt.get("score", 100)); tun = int(opt.get("tunableSettingsCount", 0)); tabs = int(m.get("totalTabs", 0))
    mac_bad = (float(mac.get("temp5mAvgC") or 0) >= 80) or (mac.get("memoryPressure") not in (None, "", "normal"))
    fl = run_fleet_lint(args.lint_cmd)
    sig = {"e": e, "w": w, "a": acts, "tun": tun, "low": sc < 60, "tabs": tabs >= 45, "mac": mac_bad}
    if fl:
        sig["fl"] = fl
    has = bool(e or w or acts or tun > 0 or sc < 60 or tabs >= 45 or mac_bad or fl)
    sf = pathlib.Path.home() / "Library/Caches/orca-doctor/mobile-alert-state.json"
    try:
        st = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
    except Exception:
        st = {}
    now = time.time()
    if not args.dry_run and not has and st.get("sig"):
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps({"sig": {}, "ts": 0}), encoding="utf-8")
    cool = 4 * 3600 if (e or fl) else 12 * 3600
    trig = has and (st.get("sig") != sig or (now - float(st.get("ts", 0))) >= cool)
    exit_code = 0 if trig else 1
    if args.dry_run:
        print(json.dumps({"sig": sig, "has": has, "trig": trig, "fleetErrors": fl, "exitCode": exit_code,
                          "autoSlimPreview": auto_preview}, ensure_ascii=False, indent=2))
        return 0
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
