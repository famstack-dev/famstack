"""`stack status`: the release, the Mac and Docker, above the stacklets' rows."""

from __future__ import annotations

import platform
import shutil
import subprocess

from .. import docker, render
from ..updater import Checkout, running_version
from ..version import VERSION
from .rows import list_stacklets

# Apple Silicon's memory page, the unit of `vm_stat`.
PAGE_BYTES = 16384
GB = 1024 ** 3


def system_status(stack) -> dict:
    """The version, the runtime, the host and every key of `list_stacklets`."""
    checkout = Checkout(stack.root)
    return {
        "name": stack.product_name(),
        # What is running, not the constant in the source: the tag, plus how
        # far past it this checkout sits.
        "version": running_version(checkout.describe() if checkout.is_git() else "", VERSION),
        "release": VERSION,
        "commit": checkout.short_commit(),
        "python": platform.python_version(),
        "os": platform.system(),
        "arch": platform.machine(),
        "runtime": docker.active_context() or "default",
        "docker_version": _docker_version(),
        "host": host_stats(stack),
        "data_dir": str(stack.data),
        # Where the other devices of the house open the stack: the domain,
        # or this Mac's LAN address with the home port.
        "home_url": render.home_url(stack),
        "config": {
            "domain": stack._cfg("core", "domain", ""),
            "timezone": stack._cfg("core", "timezone", ""),
        },
        **list_stacklets(stack),
    }


def host_stats(stack) -> dict:
    """The Mac's memory and the disk of the data dir. A figure that cannot be
    read is left out, because a report without it is still useful."""
    stats = {}
    try:
        if total := _output("sysctl", "-n", "hw.memsize"):
            stats["memory_total_gb"] = round(int(total) / GB)
        if pages := _output("vm_stat"):
            stats["memory_used_gb"] = round(_used_bytes(pages) / GB, 1)
    except Exception:
        pass
    try:
        disk = shutil.disk_usage(stack.data if stack.data.exists() else stack.root)
        stats["disk_total_gb"] = round(disk.total / GB)
        stats["disk_free_gb"] = round(disk.free / GB)
        stats["disk_used_pct"] = round(disk.used / disk.total * 100)
    except Exception:
        pass
    return stats


def _used_bytes(vm_stat: str) -> int:
    """The memory in use: the active, wired and compressed pages."""
    pages = {}
    for line in vm_stat.splitlines():
        name, _, count = line.partition(":")
        if (count := count.strip().rstrip(".")).isdigit():
            pages[name.strip()] = int(count)
    return PAGE_BYTES * sum(pages.get(name, 0) for name in (
        "Pages active", "Pages wired down", "Pages occupied by compressor"))


def _docker_version() -> str:
    try:
        r = docker._docker("version", "--format", "{{.Server.Version}}",
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def _output(*command: str) -> str:
    """What `command` prints, or "" when it fails."""
    r = subprocess.run(command, capture_output=True, text=True, timeout=5)
    return r.stdout.strip() if r.returncode == 0 else ""
