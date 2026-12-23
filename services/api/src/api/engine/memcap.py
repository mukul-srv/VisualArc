"""Memory cap for a child process: RLIMIT_AS on Linux, a Job Object on Windows, nothing where neither applies (macOS).

Standard library only, and run by path (`python -I memcap.py <cpu seconds> <max file bytes> <memory bytes> argv...`)
to put the limits on a program that cannot set its own, such as the DWG converter.
"""

import ctypes
import os
import subprocess
import sys


def limit_memory(limit: int) -> None:
    """Cap this process; best effort, a platform that refuses leaves the parent's time limit."""
    if sys.platform != "win32":
        import resource

        try:
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except (ValueError, OSError) as e:
            print(f"no memory limit: {e}", file=sys.stderr)
        return
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                    ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("processes", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    info = Extended()
    info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.process_memory = limit
    job = k32.CreateJobObjectW(None, None)
    if not (job and k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # 9 = extended limits
            and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())):
        print(f"no memory limit: error {ctypes.get_last_error()}", file=sys.stderr)


def _main(cpu: int, max_file: int, memory: int, argv: list[str]) -> int:
    limit_memory(memory)
    if sys.platform == "win32":  # no exec here; the program inherits the job, and a timeout kills the whole tree
        return subprocess.run(argv, check=False).returncode
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_FSIZE, (max_file, max_file))
    os.execv(argv[0], argv)


if __name__ == "__main__":
    sys.exit(_main(*map(int, sys.argv[1:4]), sys.argv[4:]))
