"""Cross-process Windows VRAM-budgeted GPU lease semaphore for RTX 5070 Ti (16 GiB VRAM / 32 GiB RAM)."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import time
from typing import Any, Dict, Iterator, List
import uuid

DEFAULT_MAX_VRAM_GIB = 14.0
DEFAULT_MAX_RAM_GIB = 26.0
DEFAULT_LEASE_PATH = Path(__file__).resolve().parents[1] / "runs" / ".gpu_lease.json"

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


def _query_windows_process_start_ticks(pid: int) -> int | None:
    if os.name != "nt" or pid <= 0:
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return None
        if exit_code.value != STILL_ACTIVE:
            return None
        c_time, e_time, k_time, u_time = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(c_time),
            ctypes.byref(e_time),
            ctypes.byref(k_time),
            ctypes.byref(u_time),
        ):
            return None
        return (int(c_time.dwHighDateTime) << 32) | int(c_time.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def is_lease_owner_alive(pid: int, start_ticks: int | None) -> bool:
    current_ticks = _query_windows_process_start_ticks(pid)
    if current_ticks is None:
        return False
    if start_ticks is not None and current_ticks != start_ticks:
        return False
    return True


@dataclass(frozen=True)
class GpuLeaseInfo:
    lease_id: str
    owner_task: str
    pid: int
    process_start_ticks: int | None
    acquired_unix_s: float
    reserved_vram_gib: float
    exclusive: bool
    max_vram_gib: float
    max_ram_gib: float


def _release_cuda_cache() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.synchronize()
            torch.cuda.empty_cache()
    except Exception:
        pass


@contextmanager
def _short_gate_lock(gate_path: Path, timeout_s: float = 15.0) -> Iterator[None]:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            fd = os.open(str(gate_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - gate_path.stat().st_mtime > 10.0:
                    gate_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out acquiring GPU lease gate {gate_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            gate_path.unlink(missing_ok=True)
        except OSError:
            pass


def _read_live_holders(lock_file: Path) -> List[Dict[str, Any]]:
    if not lock_file.exists():
        return []
    try:
        raw = json.loads(lock_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    # Backward compatibility with single-holder dict format
    if isinstance(raw, dict) and "pid" in raw and "holders" not in raw:
        candidates = [raw]
    elif isinstance(raw, dict) and isinstance(raw.get("holders"), list):
        candidates = raw["holders"]
    else:
        return []
    live: List[Dict[str, Any]] = []
    for h in candidates:
        h_pid = int(h.get("pid", -1))
        h_ticks = h.get("process_start_ticks")
        if is_lease_owner_alive(h_pid, h_ticks):
            live.append(h)
    return live


def _write_holders(lock_file: Path, holders: List[Dict[str, Any]], max_vram_gib: float) -> None:
    if not holders:
        try:
            lock_file.unlink(missing_ok=True)
        except OSError:
            pass
        return
    tmp = lock_file.with_name(f".{lock_file.name}.{uuid.uuid4().hex[:8]}.tmp")
    payload = {
        "max_vram_gib": max_vram_gib,
        "active_vram_gib": round(sum(float(h.get("reserved_vram_gib", max_vram_gib)) for h in holders), 3),
        "holders": holders,
    }
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, lock_file)


@contextmanager
def acquire_gpu_lease(
    owner_task: str,
    lease_path: str | Path = DEFAULT_LEASE_PATH,
    timeout_s: float = 3600.0,
    poll_interval_s: float = 1.5,
    max_vram_gib: float = DEFAULT_MAX_VRAM_GIB,
    max_ram_gib: float = DEFAULT_MAX_RAM_GIB,
    estimated_vram_gib: float | None = None,
    exclusive: bool = False,
) -> Iterator[GpuLeaseInfo]:
    """Acquire VRAM-budgeted local GPU lease (concurrent when estimated_vram_gib fits within max_vram_gib)."""
    lock_file = Path(lease_path)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    gate_file = lock_file.with_name(lock_file.name + ".gate")

    req_exclusive = bool(exclusive or estimated_vram_gib is None)
    req_vram = float(max_vram_gib if req_exclusive else max(0.25, min(float(estimated_vram_gib), max_vram_gib)))
    pid = os.getpid()
    start_ticks = _query_windows_process_start_ticks(pid)
    lease_id = f"{pid}_{uuid.uuid4().hex[:8]}"
    deadline = time.monotonic() + timeout_s
    acquired_info: GpuLeaseInfo | None = None

    while True:
        with _short_gate_lock(gate_file):
            live = _read_live_holders(lock_file)
            used_vram = sum(float(h.get("reserved_vram_gib", max_vram_gib)) for h in live)
            any_excl = any(bool(h.get("exclusive", False)) for h in live)

            can_acquire = False
            if not live:
                can_acquire = True
            elif not req_exclusive and not any_excl and (used_vram + req_vram <= max_vram_gib + 1e-6):
                can_acquire = True

            if can_acquire:
                acquired_info = GpuLeaseInfo(
                    lease_id=lease_id,
                    owner_task=owner_task,
                    pid=pid,
                    process_start_ticks=start_ticks,
                    acquired_unix_s=time.time(),
                    reserved_vram_gib=req_vram,
                    exclusive=req_exclusive,
                    max_vram_gib=max_vram_gib,
                    max_ram_gib=max_ram_gib,
                )
                live.append(asdict(acquired_info))
                _write_holders(lock_file, live, max_vram_gib)
                break
            else:
                _write_holders(lock_file, live, max_vram_gib)

        if time.monotonic() >= deadline:
            holder_desc = lock_file.read_text(encoding="utf-8") if lock_file.exists() else "unknown"
            raise TimeoutError(
                f"Timed out waiting {timeout_s:.1f}s for GPU lease ({req_vram:.2f} GiB): {holder_desc}"
            )
        time.sleep(poll_interval_s)

    assert acquired_info is not None
    try:
        yield acquired_info
    finally:
        _release_cuda_cache()
        try:
            with _short_gate_lock(gate_file):
                live = _read_live_holders(lock_file)
                remaining = [h for h in live if h.get("lease_id") != lease_id]
                _write_holders(lock_file, remaining, max_vram_gib)
        except OSError:
            pass
