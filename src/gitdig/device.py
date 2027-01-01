"""Facts about the computer gitdig runs on, to compare with what a project says it needs: the
operating system, its version, the chip, total memory and the GPU maker. Nothing that names the
computer or its owner. A fact that cannot be read is None; nothing here raises."""

import ctypes
import platform
import re
import shutil
import sys
from collections.abc import Callable

SYSTEMS = {"darwin": "macos", "win32": "windows", "linux": "linux"}
MACHINES = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}
VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}")


def facts() -> dict[str, str | float | None]:
    """This computer's os, version, chip, memory_gb and gpu, None for any that cannot be read."""
    system = SYSTEMS.get(sys.platform)
    chip = _try(_chip, system)
    # Apple silicon has only its own GPU. Elsewhere only NVIDIA's tool says which GPU there is.
    gpu = "apple" if system == "macos" and chip == "arm64" else _try(_nvidia)
    return {
        "os": system,
        "version": _try(_version, system),
        "chip": chip,
        "memory_gb": _try(_memory, system),
        "gpu": gpu,
    }


def _try(read: Callable, *args: object):
    try:
        return read(*args)
    except Exception:
        return None


def _version(system: str | None) -> str | None:
    if system == "macos":
        version = platform.mac_ver()[0]
    elif system == "windows":
        # Windows 11 still says 10.0, with build 22000 or higher.
        major, _, build = platform.version().split(".")[:3]
        version = ("11" if int(build) >= 22000 else "10") if major == "10" else ""
    else:
        return None  # Linux distributions number their versions each their own way.
    return version if VERSION.fullmatch(version) else None


def _chip(system: str | None) -> str | None:
    # Python built for Intel runs on Apple silicon through Rosetta and then calls itself x86_64.
    if system == "macos" and _sysctl("hw.optional.arm64") == 1:
        return "arm64"
    return MACHINES.get(platform.machine().lower())


def _memory(system: str | None) -> float | None:
    total = None
    if system == "macos":
        total = _sysctl("hw.memsize")
    elif system == "linux":
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) * 1024
                    break
    elif system == "windows":
        total = _windows_memory()
    return round(total / 2**30, 1) if total else None


def _nvidia() -> str | None:
    return "nvidia" if shutil.which("nvidia-smi") else None


def _sysctl(name: str) -> int | None:
    sysctlbyname = ctypes.CDLL(None).sysctlbyname
    sysctlbyname.argtypes = [
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    sysctlbyname.restype = ctypes.c_int
    value, size = ctypes.c_uint64(0), ctypes.c_size_t(8)
    if sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0) != 0:
        return None
    return value.value


def _windows_memory() -> int | None:
    class Status(ctypes.Structure):  # MEMORYSTATUSEX
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong)
            for name in (
                "ullTotalPhys",
                "ullAvailPhys",
                "ullTotalPageFile",
                "ullAvailPageFile",
                "ullTotalVirtual",
                "ullAvailVirtual",
                "ullAvailExtendedVirtual",
            )
        ]

    status = Status()
    status.dwLength = ctypes.sizeof(Status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return status.ullTotalPhys
