"""Report Windows physical and committed memory without importing the ML stack."""

import ctypes
import sys


def status():
    if sys.platform != "win32":
        raise OSError("Use Windows GlobalMemoryStatusEx on the training workstation.")
    info = (ctypes.c_uint64 * 8)()
    info[0] = ctypes.sizeof(info)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        raise ctypes.WinError()
    return {"physical_free_mib": info[2] // 2**20, "commit_free_mib": info[4] // 2**20}


if __name__ == "__main__":
    print(status())
