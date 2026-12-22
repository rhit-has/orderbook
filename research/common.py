"""Paths and helpers shared by the research scripts."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "default.cfg"


def qt_binary():
    for path in ("build/qt", "build/Release/qt.exe", "build/qt.exe"):
        if (ROOT / path).exists():
            return ROOT / path
    raise SystemExit("The C++ program isn't built yet. Run: python run.py build")


def qt(*args):
    """Runs the C++ engine and returns what it printed."""
    r = subprocess.run([str(qt_binary()), *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"qt {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def data_args(data_dir):
    args = ["--config", CONFIG, "--bars", Path(data_dir) / "bars.csv"]
    macro = Path(data_dir) / "macro.csv"
    return args + (["--macro", macro] if macro.exists() else [])
