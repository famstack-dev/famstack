"""What an admin checks first on the Mac: recent errors and the machine.

    ./stack errors --since 2h    # error lines of every container
    ./stack host                 # memory, disk, uptime, use by stacklet

What counts as an error is decided in `stack.logscan`.
"""

from __future__ import annotations

import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .. import docker, listing, logscan
from ..prompt import BOLD, DIM, GREEN, RED, RESET, TEAL
from .common import print_json, refuse


_DURATION = re.compile(r"^\d+[smh]$")


def handle_errors(stck, args):
    """Error lines from every stacklet's containers over a recent window.

    One question across the whole stack, because nobody opens the log of
    each sidecar. What counts as an error lives in logscan.py. This is the
    I/O around it.
    """
    since = args.since
    if not _DURATION.match(since):
        refuse(f"--since takes a duration such as 30m or 24h, not '{since}'")

    known = {s["id"] for s in stck.discover()}
    containers = [c for c in docker.stack_containers() if c["stacklet"] in known]
    with ThreadPoolExecutor(max_workers=8) as pool:
        scans = list(pool.map(
            lambda c: logscan.scan(docker.container_logs(c["name"], since)), containers))

    found = [{"stacklet": c["stacklet"], "container": c["name"], **scan}
             for c, scan in zip(containers, scans) if scan["count"]]
    found.sort(key=lambda e: e["last_at"] or "", reverse=True)
    report = {"since": since, "scanned": len(containers), "containers": found}

    if args.json:
        print_json(report)
        return

    print()
    if not found:
        print(f"  {GREEN}✓{RESET}  No errors in the last {since} "
              f"across {len(containers)} containers.\n")
        return
    for entry in found:
        noun = "error" if entry["count"] == 1 else "errors"
        print(f"  {RED}✗{RESET}  {BOLD}{entry['container']}{RESET}  "
              f"{entry['count']} {noun} in the last {since}")
        for line in entry["lines"][-3:]:
            print(f"     {DIM}{line['text'][:160]}{RESET}")
        print(f"     {DIM}more:{RESET} {TEAL}./stack logs {entry['stacklet']}{RESET}\n")


def _uptime_seconds() -> int | None:
    """Seconds since boot, from `sysctl kern.boottime` (`{ sec = 1727..., ...}`)."""
    try:
        r = subprocess.run(["sysctl", "-n", "kern.boottime"],
                           capture_output=True, text=True, timeout=5)
        match = re.search(r"sec = (\d+)", r.stdout)
        return int(time.time()) - int(match.group(1)) if match else None
    except Exception:
        return None


def handle_host(stck, args):
    """The machine: memory, disk, uptime, and what each stacklet uses.

    Stacklet figures come from `docker stats`. A stacklet that runs on the
    host itself (the AI server) has none, because its processes are not
    containers.
    """
    known = {s["id"] for s in stck.discover()}
    stats = docker.container_stats()
    per_stacklet: dict[str, dict] = {}
    for c in docker.stack_containers():
        if c["stacklet"] not in known or c["name"] not in stats:
            continue
        entry = per_stacklet.setdefault(
            c["stacklet"], {"id": c["stacklet"], "memory_bytes": 0, "cpu_pct": 0.0, "containers": 0})
        entry["memory_bytes"] += stats[c["name"]]["memory_bytes"]
        entry["cpu_pct"] = round(entry["cpu_pct"] + stats[c["name"]]["cpu_pct"], 1)
        entry["containers"] += 1

    report = {
        **listing.host_stats(stck),
        "uptime_seconds": _uptime_seconds(),
        "stacklets": sorted(per_stacklet.values(), key=lambda e: e["memory_bytes"], reverse=True),
    }

    if args.json:
        print_json(report)
        return

    print(f"\n  {BOLD}Host{RESET}")
    if "memory_total_gb" in report:
        print(f"    Memory   {report.get('memory_used_gb', '?')} of {report['memory_total_gb']} GB used")
    if "disk_total_gb" in report:
        print(f"    Disk     {report['disk_free_gb']} GB free of {report['disk_total_gb']} GB "
              f"({report['disk_used_pct']}% used)")
    if report["uptime_seconds"] is not None:
        days, rest = divmod(report["uptime_seconds"], 86400)
        print(f"    Up       {days} days, {rest // 3600} hours")
    if report["stacklets"]:
        print(f"\n  {BOLD}Stacklets by memory{RESET}")
        for e in report["stacklets"]:
            print(f"    {e['id']:<12}{e['memory_bytes'] / 1024 ** 3:>6.2f} GB"
                  f"   {e['cpu_pct']:>5.1f}% CPU   {DIM}{e['containers']} containers{RESET}")
    print()
