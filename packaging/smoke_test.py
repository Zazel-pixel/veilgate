"""Check a frozen build works on this machine: server health, masking with the session
token, the Claude Code add-on bundled, setup dry run, doctor, a masked file copy,
start and stop.

python packaging/smoke_test.py dist/frozen/veilgate
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

folder = Path(sys.argv[1])
exe = folder / ("veilgate.exe" if os.name == "nt" else "veilgate")
home = Path(tempfile.mkdtemp(prefix="veilgate-smoke-"))
env = {
    **os.environ,
    "VEILGATE_PORT": "8799",
    "VEILGATE_URL": "http://127.0.0.1:8799",
    "VEILGATE_JOURNAL": "0",  # no keystore on a CI runner
    "XDG_CONFIG_HOME": str(home),
    "APPDATA": str(home),
}
mods = list(folder.rglob("claude-code-mod/hooks/register.ts"))
assert mods, "the Claude Code add-on is not bundled"
licences = folder / "_internal" / "licenses"
for name in (
    "veilgate/LICENSE",
    "veilgate/NOTICE",
    "fr_core_news_md",
    "presidio_analyzer",
    "python",
):
    assert (licences / name).exists(), f"licence missing from the build: {name}"
print(f"licences bundled for {len(list(licences.iterdir()))} packages")

out = subprocess.run([exe, "setup", "--dry-run", "--root", str(folder)], env=env,
                     capture_output=True, text=True, timeout=120)  # fmt: skip
print(out.stdout)
assert out.returncode == 0 and "dry run" in out.stdout, out.stderr


def veilgate(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([exe, *args], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)  # fmt: skip


server = subprocess.Popen([exe, "serve"], env=env)
try:
    for _ in range(120):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8799/healthz", timeout=2) as r:
                health = json.load(r)
                break
        except OSError:
            time.sleep(1)
    else:
        raise SystemExit("server did not start")
    assert health["status"] == "ok", health
    req = urllib.request.Request(
        "http://127.0.0.1:8799/veil/mask",
        data=json.dumps(
            {
                "session": "smoke-test",
                "texts": ["Écris à Hélène Dupuis (helene.dupuis@exemple.fr)."],
            }
        ).encode(),
        headers={
            "content-type": "application/json",
            "x-veilgate-token": (home / "veilgate" / "token").read_text().strip(),
        },
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        masked = json.load(r)["texts"][0]
    print(masked)
    assert masked == "Écris à <PERSON_1> (<EMAIL_1>).", masked
    doctor = veilgate("doctor")
    assert "A test sentence comes back masked" in doctor.stdout, doctor.stdout + doctor.stderr
    # The hook that blocks a prompt when the Claude Code add-on did not run, as Claude Code
    # starts it: on Windows, the build without a console.
    guard = folder / ("veilgate-server.exe" if os.name == "nt" else "veilgate")
    marks = home / "veilgate" / "alive"
    marks.mkdir()
    (marks / "s-1.a").touch()
    for expected in ("", "block"):
        began = time.monotonic()
        said = subprocess.run([guard, "hook", "addon"], env=env, capture_output=True, timeout=60,
                              input=b'{"session_id": "s-1", "prompt": "x"}')  # fmt: skip
        assert said.returncode == 0, said.stderr
        assert (json.loads(said.stdout or b"{}").get("decision", "")) == expected, said.stdout
        print(f"guard hook: {expected or 'let through'} in {time.monotonic() - began:.2f} s")
    contract = home / "contrat.docx.txt"
    contract.write_bytes("Cliente : Hélène Dupuis.\r\n".encode("cp1252"))  # an old program's file
    copy = veilgate("file", "mask", str(contract))
    [masked_file] = home.glob("*(masked).txt")
    assert "Dupuis" not in masked_file.read_text(encoding="utf-8-sig"), copy.stdout
    assert "stopping" in veilgate("stop").stdout
    server.wait(timeout=30)
    assert "running at" in veilgate("start").stdout  # in the background, as the add-on does
    assert "stopping" in veilgate("stop").stdout
finally:
    if server.poll() is None:
        server.terminate()
print("smoke test passed")
