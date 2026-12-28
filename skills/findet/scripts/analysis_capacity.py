"""Admit bounded local analysis using host headroom, without inspecting business records."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

from finmath import FinDataError, configured_workspace, workspace_write_path

MIB = 1024 * 1024


def _available_mib() -> int | None:
    """Prefer host-native sources. Limit Linux readings by the current container when visible."""
    if sys.platform == "win32":
        import ctypes

        class Memory(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                        ("available", ctypes.c_uint64), ("remaining", ctypes.c_uint64 * 5)]

        state = Memory()
        state.size = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            return int(state.available // MIB)
    if sys.platform.startswith("linux"):
        try:
            line = next(s for s in Path("/proc/meminfo").read_text().splitlines() if s.startswith("MemAvailable:"))
            available = int(line.split()[1]) * 1024
            group = Path("/sys/fs/cgroup")
            if (group / "memory.max").is_file():
                limit = (group / "memory.max").read_text().strip()
                if limit != "max":
                    available = min(available, max(0, int(limit) - int((group / "memory.current").read_text())))
            return available // MIB
        except (OSError, ValueError, StopIteration):
            return None
    try:
        import psutil
        return int(psutil.virtual_memory().available // MIB)
    except (ImportError, OSError, AttributeError):
        return None


def capacity(paths: list[Path], case_dir: str = "", output: Path | None = None,
             ceiling: dict[str, int] | None = None) -> dict[str, Any]:
    """A conservative admission check, never a guarantee of peak process memory."""
    workspace = case_dir or configured_workspace()
    folder = workspace_write_path(workspace) if workspace else Path.cwd()
    volumes = [folder]
    if output is not None:
        volumes.append(output.parent)
    free = []
    for path in volumes:
        while not path.exists() and path != path.parent:
            path = path.parent
        free.append(shutil.disk_usage(path).free // MIB)
    disk = min(free)
    ram = _available_mib()
    cpus = os.cpu_count() or 1
    affinity = getattr(os, "sched_getaffinity", None)
    if affinity is not None:
        cpus = min(cpus, len(affinity(0)))
    size = sum(path.stat().st_size for path in paths)
    # This is an input-size screen only. Joins, compression and skew can expand beyond it.
    cost = sum(path.stat().st_size * (8 if path.suffix.lower() in {".parquet", ".xlsx", ".xlsb", ".zip"} else 3)
               for path in paths)
    memory = min(512, ram // 4) if ram is not None else 64
    scratch = min(1024, disk // 5) if workspace else 0
    limits = {"memory_mib": memory, "scratch_mib": scratch,
              "threads": 2 if cpus >= 4 and memory >= 256 else 1, "seconds": 120}
    for key, value in (ceiling or {}).items():
        if key not in limits or value < (0 if key == "scratch_mib" else 1):
            raise FinDataError("Use positive limits. A zero scratch limit disables disk spill.")
        limits[key] = min(value, limits[key])
    reasons = []
    if ram is None and size > MIB:
        reasons.append("Available memory could not be measured for this input size.")
    if ram is not None and ram < 512:
        reasons.append("Available memory is low.")
    if disk < 512:
        reasons.append("Free disk space is low.")
    if cost > (limits["memory_mib"] + limits["scratch_mib"]) * MIB:
        reasons.append("The input may exceed the local memory and scratch allowance.")
    return {"status": "hold" if reasons else "within_limits", "reasons": reasons, "input_bytes": size,
            "available_memory_mib": ram, "free_disk_mib": disk, "logical_cpus": cpus,
            "limits": limits,
            "next_step": ("Use a smaller period, an existing report or a separately approved machine." if reasons else
                          "Start with a representative slice. Check joins and output size before expanding.")}


def check_intake(paths: list[Path], *, ocr: bool = False) -> None:
    """Screen demanding in-memory conversions before reading the first row."""
    if not ocr and sum(p.stat().st_size for p in paths) < 16 * MIB:
        return
    plan = capacity(paths)
    available = plan["available_memory_mib"]
    if plan["status"] == "hold" or available is None or (ocr and available < 2048) or (
        plan["input_bytes"] * 12 > (available // 2) * MIB
    ):
        raise FinDataError("Insufficient confirmed headroom for this conversion. Use a smaller export, "
                           "a bounded local query or another approved machine.")
