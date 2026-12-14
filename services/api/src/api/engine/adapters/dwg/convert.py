"""DWG -> DXF through LibreDWG's `dwg2dxf` (GPL, run as a separate process), else the ODA File Converter
(free download, NOT bundled: its licence forbids redistribution).

`dwg2dxf` is found through `DWG2DXF_PATH` or PATH; ODA through `ODA_CONVERTER_PATH` or the usual install
locations. Either is run without a shell, on a private temp directory, with a timeout. The DXF it writes then goes through the normal
DXF pipeline. Without the converter, or when it fails, the user gets a plain InputError.
"""

import glob
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from api.engine.adapters.dxf.reader import InputError
from api.engine.limits import parser_slot
from api.engine.settings import DEFAULTS

ENV = "ODA_CONVERTER_PATH"
LIBREDWG_ENV = "DWG2DXF_PATH"
OUTPUT_VERSION = "ACAD2018"  # a DXF version ezdxf reads
INSTALL_HELP = (
    "DWG files need LibreDWG (dwg2dxf) or the free ODA File Converter, which this app does not bundle. Download it from "
    "https://www.opendesign.com/guestfiles/oda_file_converter, install it, and either keep the default "
    f"install folder or set the {ENV} environment variable to the ODAFileConverter executable. "
    "Or save the drawing as DXF in your CAD program and upload that."
)


def is_dwg(path: Path) -> bool:
    """DWG header sniff: `AC10xx` (R13 and later), not the file name."""
    with path.open("rb") as f:
        return f.read(6).startswith(b"AC10")


def _usable(p: Path) -> bool:
    return p.is_file() and os.access(p, os.X_OK)


def _candidates() -> list[str]:
    if sys.platform == "win32":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        return [m for r in roots for m in glob.glob(str(Path(r) / "ODA" / "ODAFileConverter*" / "ODAFileConverter.exe"))]
    if sys.platform == "darwin":
        return ["/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter"]
    return ["/usr/bin/ODAFileConverter", "/usr/local/bin/ODAFileConverter",
            *glob.glob("/opt/ODAFileConverter*/ODAFileConverter"), *glob.glob("/opt/ODAFileConverter*/usr/bin/ODAFileConverter")]


def find_libredwg() -> Path | None:
    env = os.environ.get(LIBREDWG_ENV)
    if env:
        p = Path(env).expanduser().resolve()
        if not _usable(p):
            raise InputError(f"{LIBREDWG_ENV} is set but is not an executable file ({p.name}). {INSTALL_HELP}")
        return p
    which = shutil.which("dwg2dxf")
    return Path(which).resolve() if which else None


def find_converter() -> Path | None:
    """The configured converter, else the first one found; None when there is none. An env var that
    points at something unusable is an error, not a silent fallback."""
    env = os.environ.get(ENV)
    if env:
        p = Path(env).expanduser().resolve()
        if not _usable(p):
            raise InputError(f"{ENV} is set but is not an executable file ({p.name}). {INSTALL_HELP}")
        return p
    which = shutil.which("ODAFileConverter")
    for c in ([which] if which else []) + _candidates():
        p = Path(c).resolve()
        if _usable(p):
            return p
    return None


def _run(argv: list[str], timeout: float, **kw) -> subprocess.CompletedProcess:
    """subprocess.run, but on POSIX the converter gets its own process group and a timeout kills the whole
    group (the converter's helper processes included), not just the converter."""
    group = os.name == "posix"
    # false positive: the rule is about Python < 3.6
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",  # nosemgrep: python.lang.compatibility.python36.python36-compatibility-Popen1
                          start_new_session=group, **kw) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if group:
                os.killpg(proc.pid, signal.SIGKILL)
            else:  # Windows: the whole tree, or a helper holding the pipes keeps communicate() waiting
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
                proc.kill()
            proc.communicate()
            raise
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)


@parser_slot
def convert_in_place(path: Path) -> None:
    """Replace the DWG at `path` by its DXF (same path, so the upload id and everything after it is unchanged)."""
    libre = find_libredwg()
    exe = libre or find_converter()
    name = "LibreDWG converter" if libre else "ODA File Converter"
    if exe is None:
        raise InputError(INSTALL_HELP)
    with tempfile.TemporaryDirectory(prefix="dwg-") as tmp:
        src_dir, out_dir = Path(tmp, "in"), Path(tmp, "out")
        src_dir.mkdir()
        out_dir.mkdir()
        shutil.copyfile(path, src_dir / "drawing.dwg")  # fixed names: no client string reaches the command line
        # an untrusted file goes to a third-party binary: it sees no server secrets, only what it needs to run
        env = {"PATH": os.environ.get("PATH", ""), "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp, "HOME": tmp}
        if sys.platform == "win32":
            env.update({k: os.environ[k] for k in ("SystemRoot", "ProgramData", "SystemDrive") if k in os.environ})
            env.update(USERPROFILE=tmp, APPDATA=tmp, LOCALAPPDATA=tmp)  # a private profile, not the server's
        else:
            env["QT_QPA_PLATFORM"] = "offscreen"  # headless Linux; the Windows build has no such plugin and exits
        dxf = out_dir / "drawing.dxf"
        argv = ([str(exe), "-y", "-o", str(dxf), str(src_dir / "drawing.dwg")] if libre
                else [str(exe), str(src_dir), str(out_dir), OUTPUT_VERSION, "DXF", "0", "1", "drawing.dwg"])
        try:
            r = _run(argv,
                     timeout=DEFAULTS.dwg_convert_timeout_s, shell=False, env=env, cwd=tmp)
        except subprocess.TimeoutExpired as e:
            raise InputError(f"the DWG conversion took longer than {DEFAULTS.dwg_convert_timeout_s:g} s and was "
                             "stopped; save the drawing as DXF and upload that") from e
        except OSError as e:
            raise InputError(f"the {name} could not be started ({e.strerror or e}). {INSTALL_HELP}") from e
        if r.returncode != 0 or not dxf.is_file() or dxf.stat().st_size == 0:
            raise InputError(f"the {name} could not convert this DWG (corrupt, or a version it does "
                             "not read); save the drawing as DXF in your CAD program and upload that")
        if dxf.stat().st_size > DEFAULTS.max_dxf_bytes:
            raise InputError(f"the converted DXF is over the {DEFAULTS.max_dxf_bytes / 2**20:g} MB limit; "
                             "save the drawing as a smaller DXF and upload that")
        shutil.copyfile(dxf, path)
