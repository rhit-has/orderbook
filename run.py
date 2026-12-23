"""One command for each step. Start with: python run.py demo"""
import argparse
from datetime import date
import errno
from http.client import HTTPConnection, HTTPException
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
sys.path.insert(0, str(ROOT / "research"))


def build():
    if os.name == "nt" and not shutil.which("cmake"):
        # Visual Studio Build Tools bundles CMake outside the normal PATH.
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            if not os.environ.get(var):
                continue
            vs = Path(os.environ[var]) / "Microsoft Visual Studio"
            matches = sorted(vs.glob("*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe"))
            if matches:
                os.environ["PATH"] = str(matches[-1].parent) + os.pathsep + os.environ["PATH"]
                break
    if not shutil.which("cmake"):
        raise SystemExit("Install CMake and a C++17 compiler, then retry.")
    subprocess.run(["cmake", "-S", ROOT, "-B", ROOT / "build", "-DCMAKE_BUILD_TYPE=Release"], check=True)
    subprocess.run(["cmake", "--build", ROOT / "build", "--config", "Release", "--parallel"], check=True)


def research(data, out, label):
    from evaluate import evaluate
    from train import train

    evaluate(data, out, train(data, out), label)


def existing_service(port, frontend):
    """Only direct the user to a verified local Orderbook instance."""
    connection = HTTPConnection(HOST, port, timeout=1)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        if response.status != 200:
            return False
        health = json.loads(response.read(4096))
        if not isinstance(health, dict) or health.get("mode") != "simulation":
            return False
        if health.get("engine") not in ("online", "offline"):
            return False
        connection.request("GET", "/" if frontend else "/openapi.json")
        response = connection.getresponse()
        if response.status != 200:
            return False
        if frontend:
            return b"<title>Orderbook" in response.read(4096)
        return json.loads(response.read(65536))["info"]["title"] == "Orderbook"
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return False
    finally:
        connection.close()


def serve(port, frontend):
    # Reserve the port before building. Pass that same socket to Uvicorn so
    # another launch cannot claim it between the check and server startup.
    url = f"http://{HOST}:{port}/" + ("" if frontend else "docs")
    try:
        listener = socket.create_server((HOST, port))
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, 10048, 10013):
            raise
        if existing_service(port, frontend):
            print(f"Orderbook is already running. Open {url}")
            return
        alternative = 8001 if port != 8001 else 8002
        command = "dashboard" if frontend else "api"
        raise SystemExit(
            f"Port {port} is in use or unavailable. To start a separate session, "
            f"run python run.py {command} --port {alternative}"
        ) from None
    with listener:
        build()
        if frontend:
            build_frontend()
        import uvicorn

        config = uvicorn.Config("api.main:app", host=HOST, port=port, workers=1, access_log=False)
        server = uvicorn.Server(config)
        print(f"Starting Orderbook at {url} (Ctrl+C to stop)", flush=True)
        try:
            server.run(sockets=[listener])
        except KeyboardInterrupt:
            return
        if not server.started:
            raise SystemExit("Orderbook failed to start.")


def build_frontend():
    directory = ROOT / "frontend"
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise SystemExit("Install Node.js 22.12+ with npm, or use python run.py api.")
    if not (directory / "node_modules" / "vite").is_dir():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=directory, check=True)
    subprocess.run([npm, "run", "build"], cwd=directory, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["demo", "real", "holdout", "paper", "reset-stop", "test", "bench", "build",
                                    "dashboard", "api"],
                   help="Use test for offline checks, demo for synthetic data or holdout for a fixed historical split.")
    p.add_argument("--start", help="holdout only: first evaluation date (YYYY-MM-DD)")
    p.add_argument("--data-dir", type=Path, help="holdout only: directory with bars.csv and optional macro.csv")
    p.add_argument("--submit", action="store_true", help="paper only: actually send the orders")
    p.add_argument("--port", type=int, help="dashboard or api only: local port (default 8000)")
    p.add_argument("--no-download", action="store_true", help="reuse data already in data/real")
    a = p.parse_args()
    if a.port is not None and (a.step not in ("dashboard", "api") or not 1 <= a.port <= 65535):
        p.error("--port requires dashboard or api and a number from 1 to 65535")
    if a.submit and a.step != "paper":
        p.error("--submit is only valid with paper")
    if a.step != "holdout" and (a.start is not None or a.data_dir is not None):
        p.error("--start and --data-dir require holdout")
    if a.step == "reset-stop":
        from paper_trade import reset_stop

        reset_stop(ROOT / "state")
        return
    if a.step == "holdout":
        try:
            if date.fromisoformat(a.start).isoformat() != a.start:
                raise ValueError
        except (TypeError, ValueError):
            p.error("holdout requires --start YYYY-MM-DD")
    if a.step in ("dashboard", "api"):
        serve(a.port or 8000, a.step == "dashboard")
        return
    build()
    real, out = ROOT / "data" / "real", ROOT / "out" / "real"
    if a.step in ("real", "paper", "holdout") and not a.no_download and not a.data_dir:
        from fetch_data import fetch

        fetch(real)
    if a.step == "demo":
        from make_synthetic import make

        make(ROOT / "data" / "demo")
        research(ROOT / "data" / "demo", ROOT / "out" / "demo", "SIMULATED, not real markets")
    elif a.step == "real":
        research(real, out, "real prices, 11 ETFs")
    elif a.step == "holdout":
        from holdout import run

        try:
            run(a.data_dir or real, ROOT / "out" / "holdout" / a.start, a.start)
        except (ValueError, FileNotFoundError) as exc:
            p.error(str(exc))
    elif a.step == "paper":
        if not (out / "models").exists():
            raise SystemExit("No trained models yet. Run: python run.py real")
        from paper_trade import run

        run(real, out / "models", ROOT / "state", submit=a.submit)
    elif a.step == "bench":
        subprocess.run([next(x for x in (ROOT / "build/bench_orderbook", ROOT / "build/Release/bench_orderbook.exe",
                                         ROOT / "build/bench_orderbook.exe") if x.exists())], check=True)
    elif a.step == "test":
        subprocess.run(["ctest", "--test-dir", ROOT / "build", "-C", "Release", "--output-on-failure"], check=True)
        sys.exit(subprocess.run([sys.executable, "-m", "pytest", "-q", ROOT / "tests"]).returncode)


if __name__ == "__main__":
    main()
