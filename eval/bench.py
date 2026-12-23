"""Speed and memory of a running veilgate, as an employee's computer would run it.

    uv run python eval/bench.py                          # the packaged program if built
    uv run python eval/bench.py --level thorough         # with the local model
    uv run python eval/bench.py --command "uv run veilgate"

Starts the server in a temporary folder (its own token, no journal, no keystore access),
then measures: time until /healthz first answers 200, the delay of /veil/mask on texts of
200, 2,000 and 20,000 characters (median and 95th percentile; every text is new, so the
detection cache never helps), memory at rest and at peak (the whole process tree). Prints
the machine it ran on and writes eval/out/bench.json.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shlex
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

HERE = Path(__file__).parent
FROZEN = (
    HERE.parent
    / "dist"
    / "frozen"
    / "veilgate"
    / ("veilgate.exe" if os.name == "nt" else "veilgate")
)
SIZES = (200, 2_000, 20_000)
SENTENCE = (
    "Le dossier de Mme Hélène Dupuis (helene.dupuis@exemple.fr, 06 12 34 56 78) est suivi "
    "par Paul Girard, 12 rue des Lilas, 69003 Lyon. "
)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tree_rss(proc: psutil.Process) -> int:
    total = 0
    for p in [proc, *proc.children(recursive=True)]:
        with contextlib.suppress(psutil.Error):
            total += p.memory_info().rss
    return total


def text_of(size: int, salt: int) -> str:
    body = (SENTENCE * (size // len(SENTENCE) + 1))[: size - 12]
    return f"{body} réf. {salt:06d}"


def call(url: str, token: str, payload: dict) -> float:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json", "x-veilgate-token": token},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as resp:
        resp.read()
    return (time.perf_counter() - t0) * 1000


def machine() -> dict:
    cpu = platform.processor()
    if not cpu and Path("/proc/cpuinfo").exists():
        cpu = next(
            (
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            "",
        )
    return {
        "os": f"{platform.system()} {platform.release()}",
        "cpu": cpu or platform.machine(),
        "cores": psutil.cpu_count(logical=True),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--command", help="how to start veilgate (default: the packaged program)")
    parser.add_argument("--level", default="standard", choices=["standard", "thorough"])
    parser.add_argument("--runs", type=int, default=20, help="calls per text size")
    args = parser.parse_args()
    command = shlex.split(args.command) if args.command else [str(FROZEN)]
    if not args.command and not FROZEN.exists():
        sys.exit(f"{FROZEN} not built; build it (docs/INSTALL.md) or pass --command")

    port = free_port()
    with tempfile.TemporaryDirectory() as home:
        env = {
            **os.environ,
            "XDG_CONFIG_HOME": home,
            "APPDATA": home,
            "VEILGATE_PORT": str(port),
            "VEILGATE_JOURNAL": "0",
            "VEILGATE_LEVEL": args.level,
            "VEILGATE_DEMO": "0",
        }
        if os.name != "nt":
            env.pop("APPDATA")
        base = f"http://127.0.0.1:{port}"
        started = time.perf_counter()
        server = subprocess.Popen(
            command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        proc = psutil.Process(server.pid)
        try:
            while True:
                if server.poll() is not None:
                    sys.exit("veilgate exited during start-up")
                try:
                    with urllib.request.urlopen(f"{base}/healthz", timeout=5) as resp:
                        if resp.status == 200:
                            break
                except OSError:
                    pass
                if time.perf_counter() - started > 600:
                    sys.exit("veilgate did not become healthy within 10 minutes")
                time.sleep(0.2)
            ready_s = time.perf_counter() - started
            time.sleep(2)
            rest = tree_rss(proc)
            token = (Path(home) / "veilgate" / "token").read_text().strip()
            peak, delays, salt = rest, {}, 0
            for size in SIZES:
                times = []
                for _ in range(args.runs):
                    salt += 1
                    payload = {"session": f"bench-{salt:06d}", "texts": [text_of(size, salt)]}
                    times.append(call(f"{base}/veil/mask", token, payload))
                    peak = max(peak, tree_rss(proc))
                delays[size] = {
                    "median_ms": round(statistics.median(times), 1),
                    "p95_ms": round(statistics.quantiles(times, n=20)[18], 1),
                }
        finally:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()

    result = {
        "date": time.strftime("%Y-%m-%d"),
        "command": " ".join(command),
        "level": args.level,
        "machine": machine(),
        "ready_s": round(ready_s, 1),
        "memory_rest_mb": round(rest / 2**20),
        "memory_peak_mb": round(peak / 2**20),
        "delay": delays,
    }
    (HERE / "out").mkdir(exist_ok=True)
    out = HERE / "out" / f"bench-{args.level}.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    m = result["machine"]
    print(f"{m['os']}, {m['cpu']}, {m['cores']} threads, {m['memory_gb']} GB — level {args.level}")
    print(
        f"ready after {result['ready_s']} s; memory {result['memory_rest_mb']} MB at rest, "
        f"{result['memory_peak_mb']} MB at peak"
    )
    for size, d in delays.items():
        print(f"{size:>6} characters: median {d['median_ms']} ms, 95th percentile {d['p95_ms']} ms")
    print(f"-> {out.relative_to(HERE.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
