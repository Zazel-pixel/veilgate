# PyInstaller spec: one folder holding `veilgate` (console) and, on Windows,
# `veilgate-server` (no console window, started at login by `veilgate setup`).
#     uv run --group build pyinstaller packaging/veilgate.spec --noconfirm
import re
import sys
from importlib.metadata import distribution, packages_distributions
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

datas, binaries, hidden = [], [], []
for package in (
    "veilgate", "spacy", "thinc", "presidio_analyzer", "fr_core_news_md", "phonenumbers",
    "mcp", "uvicorn", "openpyxl", "tldextract", "spacy_legacy", "spacy_loggers", "keyring",
):
    # The libraries' own tests are hundreds of modules nobody runs here.
    d, b, h = collect_all(package, filter_submodules=lambda name: ".tests" not in name)
    datas += [(src, to) for src, to in d if "tests" not in to.replace("\\", "/").split("/")]
    binaries += b
    hidden += h
# keyring finds its OS backends through its entry points: without its metadata the label
# journal would be silently off in the installed build.
for package in ("fr_core_news_md", "spacy", "presidio_analyzer", "mcp", "keyring"):
    datas += copy_metadata(package)

# The Claude Code add-on, installed by `veilgate setup` (its tests stay behind).
for name in (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/register.ts"):
    parent = "claude-code-mod/" + name.rpartition("/")[0]
    datas.append(("../integrations/claude-code-mod/" + name, parent))

# A clean Windows has no Visual C++ runtime; spaCy's libraries do not load without it.
if sys.platform == "win32":
    binaries += [(str(f), ".") for f in Path(sys.prefix).glob("*140*.dll")]

a = Analysis(
    ["entry.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["torch", "transformers", "tkinter", "matplotlib", "IPython", "pytest"],
    noarchive=False,
)
# Whoever receives the build receives the licences: veilgate's own, and those of every
# package that ended up in it, under `licenses/<package>/`.
LICENCE_FILE = re.compile(r"(licen[sc]e|copying|notice|authors)", re.I)
bundled = {name.split(".")[0] for name, _, _ in a.pure}
bundled |= {re.split(r"[/\\.]", dest)[0] for dest, _, _ in a.binaries}
owners = packages_distributions()
for name in sorted({d for top in bundled for d in owners.get(top, ())} - {"veilgate"}):
    metadata = [f for f in distribution(name).files or [] if f.parts[0].endswith(".dist-info")]
    found = [f for f in metadata if LICENCE_FILE.search("/".join(f.parts[1:]))]
    # Some wheels (presidio_analyzer) ship no licence text: their metadata names the licence.
    for f in found or [f for f in metadata if f.name == "METADATA"]:
        dest = "/".join(("licenses", name, *f.parts[1:]))
        a.datas.append((dest, str(f.locate()), "DATA"))
for name in ("LICENSE", "NOTICE"):
    a.datas.append((f"licenses/veilgate/{name}", str(Path(SPECPATH).parent / name), "DATA"))
for f in (Path(sys.base_prefix) / "LICENSE.txt", *Path(sys.base_prefix).glob("lib/python*/LICENSE.txt")):
    if f.is_file():
        a.datas.append(("licenses/python/LICENSE.txt", str(f), "DATA"))
        break
pyz = PYZ(a.pure)
icon = "../veilgate/data/veilgate.ico" if sys.platform == "win32" else None
console = EXE(pyz, a.scripts, [], exclude_binaries=True, name="veilgate", console=True, icon=icon)
targets = [console]
if sys.platform == "win32":
    targets.append(
        EXE(pyz, a.scripts, [], exclude_binaries=True, name="veilgate-server", console=False,
            icon=icon)
    )
COLLECT(*targets, a.binaries, a.datas, name="veilgate")
