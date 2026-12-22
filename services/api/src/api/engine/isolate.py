"""Run a parser of untrusted files (IFC, PDF) in a child process with a time and a memory limit.

`isolated(fn, *args)` calls the module-level `fn` in `python -m api.engine.isolate`; overrun or a crash is an
InputError. Memory: RLIMIT_AS on Linux, a Job Object on Windows; where neither applies (macOS) only the time
limit holds. The request is a pickle the parent writes into a private temp dir. The result channel is data only
(out.json, plus out.png for a picture): the parent never unpickles what the child wrote, and reads a bounded
number of bytes. This contains resource use and the result, it is not a security sandbox (the child has the
server user's file rights).
"""

import ctypes
import io
import json
import logging
import os
import pickle
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from api.engine.adapters.dwg.convert import _run
from api.engine.adapters.dxf.reader import InputError
from api.engine.limits import parser_slot
from api.engine.settings import DEFAULTS

log = logging.getLogger(__name__)
_SRC = str(Path(__file__).resolve().parents[2])  # the folder that holds the `api` package
_TOO_BIG = "reading this file needed too much memory (or the reader crashed); upload a smaller or simpler file"
_UNREADABLE = "the reader's result could not be used (too large or malformed); upload a smaller or simpler file"


def _read_capped(path: Path, cap: int) -> bytes:
    # the child could leave a FIFO (blocks the open) or a symlink (reads another file) under this name
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"{path.name} is not a regular file")
    with path.open("rb") as f:
        data = f.read(cap + 1)
    if len(data) > cap:
        raise ValueError(f"{path.name} is over {cap} bytes")
    return data


def _read_png(path: Path) -> Image.Image:
    # cap: an RGBA picture of the longest side we render, uncompressed
    data = _read_capped(path, DEFAULTS.underlay_max_side_px**2 * 4)
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        if im.width * im.height > DEFAULTS.underlay_max_pixels:  # header only: nothing decoded yet
            raise ValueError("the picture has too many pixels")
        return im.convert("RGB")


@parser_slot
def isolated(fn, *args, decode=None, image: bool = False, timeout: float | None = None, memory: int | None = None):
    """`fn(*args)` in the child, as parsed JSON passed through `decode` (run here, in the parent).
    `image`: `fn` returns a PIL image, which comes back as an RGB image."""
    timeout = DEFAULTS.parser_timeout_s if timeout is None else timeout
    memory = DEFAULTS.parser_memory_bytes if memory is None else memory
    with tempfile.TemporaryDirectory(prefix="parse-") as tmp:
        Path(tmp, "in").write_bytes(pickle.dumps((fn, args)))  # nosemgrep: python.lang.security.deserialization.pickle.avoid-pickle
        # an untrusted file is being read: the child sees no server secrets
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "SystemDrive") if k in os.environ}
        env.update(PYTHONPATH=_SRC, TMP=tmp, TEMP=tmp, TMPDIR=tmp, HOME=tmp, USERPROFILE=tmp, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
        try:
            r = _run([sys.executable, "-P", "-m", "api.engine.isolate", tmp, str(memory)], timeout=timeout, env=env)
        except subprocess.TimeoutExpired as e:
            raise InputError(f"reading this file took longer than {timeout:g} s and was stopped; "
                             "upload a smaller or simpler file") from e
        out = Path(tmp, "out.json")
        if r.returncode != 0 or not out.is_file():
            log.error("parser child exited %s: %s", r.returncode, r.stderr[-4000:])
            raise InputError(_TOO_BIG)
        try:  # everything the child wrote is untrusted
            result = json.loads(_read_capped(out, DEFAULTS.parser_result_max_bytes))
            if "ok" in result:
                if image:
                    return _read_png(Path(tmp, "out.png"))
                return result["ok"] if decode is None else decode(result["ok"])
            kind, message = result["kind"], str(result["message"])
            error = {"input": InputError, "oom": InputError, "bug": RuntimeError}[kind]
        except Exception as e:
            log.exception("unreadable parser result")
            raise InputError(_UNREADABLE) from e
    log.warning("parser child failed: %s", r.stderr[-4000:])
    raise error(message)


def _limit_memory(limit: int) -> None:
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


def _out_of_memory(e: BaseException | None) -> bool:
    while e is not None:  # the readers wrap everything in InputError: look through the chain
        if isinstance(e, MemoryError) or "bad_alloc" in str(e) or "bad allocation" in str(e):
            return True
        e = e.__cause__ or e.__context__
    return False


def _child(tmp: str, limit: int) -> None:
    _limit_memory(limit)
    try:
        fn, args = pickle.loads(Path(tmp, "in").read_bytes())  # NOSONAR: the parent wrote this file in a private temp dir; imports the parser, under the limit  # nosemgrep: python.lang.security.deserialization.pickle.avoid-pickle
        value = fn(*args)
        if isinstance(value, Image.Image):
            value.save(Path(tmp, "out.png"), "PNG")
            value = None
        result = json.dumps({"ok": value}, default=lambda model: model.model_dump(mode="json"))  # pydantic only
    except Exception as e:
        log.exception("parser failed")
        if _out_of_memory(e):
            kind, message = "oom", _TOO_BIG
        elif isinstance(e, InputError):
            kind, message = "input", str(e)
        else:  # a bug, not bad input: the parent raises it as one
            kind, message = "bug", f"{type(e).__name__}: {e}"
        result = json.dumps({"kind": kind, "message": message})
    Path(tmp, "out.json").write_text(result, "ascii")  # NOSONAR: `tmp` is the private temp dir the parent made


if __name__ == "__main__":
    _child(sys.argv[1], int(sys.argv[2]))
