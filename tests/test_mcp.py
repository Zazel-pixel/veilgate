"""The MCP file tools meant to replace Cowork's built-in ones."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from veilgate.mcp_server import FileVeil, VeilError  # noqa: E402

CONTRACT = (
    "Contrat de Paul Girard (paul.girard@exemple.fr).\n"
    "Signataire : PAUL GIRARD, tél 06 12 34 56 78.\n"
    "Montant : 1 200 €.\n"
)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "clients").mkdir()
    (tmp_path / "clients" / "contrat.txt").write_text(CONTRACT, encoding="utf-8")
    return tmp_path


@pytest.fixture
def veil(folder: Path, detector) -> FileVeil:
    return FileVeil([folder], detector)


def test_read_shows_labels_only(veil: FileVeil, folder: Path):
    shown = veil.read(str(folder / "clients" / "contrat.txt"))
    for value in ("Paul Girard", "PAUL GIRARD", "paul.girard@exemple.fr", "06 12 34 56 78"):
        assert value not in shown
    assert "<PERSON_1>" in shown and "<EMAIL_1>" in shown


def test_write_restores_real_values(veil: FileVeil, folder: Path):
    veil.read(str(folder / "clients" / "contrat.txt"))
    veil.write(str(folder / "clients" / "relance.txt"), "Bonjour <PERSON_1>, voir <EMAIL_1>.")
    on_disk = (folder / "clients" / "relance.txt").read_text(encoding="utf-8")
    assert on_disk == "Bonjour Paul Girard, voir paul.girard@exemple.fr."


def test_unknown_label_writes_nothing(veil: FileVeil, folder: Path):
    with pytest.raises(VeilError, match="never issued"):
        veil.write(str(folder / "x.txt"), "Bonjour <PERSON_9>.")
    assert not (folder / "x.txt").exists()


def test_edit_touches_only_the_matched_passage(veil: FileVeil, folder: Path):
    path = str(folder / "clients" / "contrat.txt")
    veil.read(path)
    veil.edit(path, "Montant : 1 200 €.", "Montant : 1 500 €, payé par <PERSON_1>.")
    on_disk = (folder / "clients" / "contrat.txt").read_text(encoding="utf-8")
    # The uppercase spelling elsewhere is untouched; the new text gets the real name.
    assert "Signataire : PAUL GIRARD" in on_disk
    assert "Montant : 1 500 €, payé par Paul Girard." in on_disk


def test_edit_across_a_label_keeps_the_original_spelling(veil: FileVeil, folder: Path):
    path = str(folder / "clients" / "contrat.txt")
    veil.read(path)
    veil.edit(path, "Signataire : <PERSON_1>,", "Signataire (client) : <PERSON_1>,")
    on_disk = (folder / "clients" / "contrat.txt").read_text(encoding="utf-8")
    assert "Signataire (client) : Paul Girard, tél" in on_disk


def test_paths_outside_the_roots_are_refused(veil: FileVeil, folder: Path):
    for path in ("/etc/passwd", str(folder / ".." / "outside.txt")):
        with pytest.raises(VeilError, match="outside"):
            veil.read(path)


def test_formats_veilgate_cannot_read_are_refused(veil: FileVeil, folder: Path):
    (folder / "scan.pdf").write_bytes(b"%PDF-1.7")
    with pytest.raises(VeilError, match="cannot inspect"):
        veil.read(str(folder / "scan.pdf"))


def test_file_names_are_masked_and_usable(veil: FileVeil, folder: Path):
    veil.read(str(folder / "clients" / "contrat.txt"))
    (folder / "clients" / "Paul Girard - notes.txt").write_text("ok", encoding="utf-8")
    listing = veil.list(str(folder / "clients"))
    assert "<PERSON_1> - notes.txt" in listing and "Paul Girard" not in listing
    assert veil.read(str(folder / "clients" / "<PERSON_1> - notes.txt")).strip().endswith("ok")


def test_search_returns_masked_lines(veil: FileVeil, folder: Path):
    veil.read(str(folder / "clients" / "contrat.txt"))
    hits = veil.search("<PERSON_1>", str(folder))
    assert "contrat.txt" in hits and "Paul Girard" not in hits and "PAUL" not in hits


async def test_real_mcp_round_trip(folder: Path):
    """Start `veilgate mcp` as Cowork would, over stdio, with the SDK's own client."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "veilgate", "mcp", "--root", str(folder)]
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"veil_read", "veil_write", "veil_edit", "veil_list", "veil_search"} <= names
        shown = await client.call_tool(
            "veil_read", {"path": str(folder / "clients" / "contrat.txt")}
        )
        text = shown.content[0].text
        assert "<PERSON_1>" in text and "Paul Girard" not in text
        await client.call_tool(
            "veil_write", {"path": str(folder / "out.txt"), "content": "Pour <PERSON_1>."}
        )
    assert (folder / "out.txt").read_text(encoding="utf-8") == "Pour Paul Girard."


def test_file_names_holding_a_surname_are_masked_and_resolve(veil: FileVeil, folder: Path):
    # The case met in a live Cowork run: the model inferred the client from the file name.
    (folder / "clients" / "contrat-dupuis.txt").write_text(
        "Client : Hélène Dupuis.", encoding="utf-8"
    )
    veil.read(str(folder / "clients" / "contrat-dupuis.txt"))  # learns "Hélène Dupuis"
    listing = veil.list(str(folder / "clients"))
    assert "dupuis" not in listing.lower()
    masked_name = next(line for line in listing.splitlines() if line.startswith("contrat-<"))
    shown = veil.read(f"{veil.shown_path(folder)}/clients/{masked_name}")
    assert "Dupuis" not in shown and "Client : <PERSON_" in shown


def test_a_shown_name_still_resolves_when_its_folder_is_masked_differently(folder, detector):
    """Seen on Windows: the folder shown before a name is learned, the file after."""
    home = folder / "Durand"
    home.mkdir()
    (home / "contrat-dupuis.txt").write_text(
        "Client : Hélène Dupuis. Vendeur : Paul Durand.", encoding="utf-8"
    )
    veil = FileVeil([home], detector)
    before = veil.shown_path(home)
    name = veil.list(str(home))
    assert "dupuis" not in name.lower()
    assert "Client : <PERSON_" in veil.read(f"{before}/{name}")


def test_relative_paths_resolve_against_the_single_root(veil: FileVeil, folder: Path):
    assert "<PERSON_1>" in veil.read("clients/contrat.txt")


def test_a_fresh_listing_already_masks_surnames_in_file_names(folder: Path, detector):
    """Live Cowork run: in a new task the first call listed the folder, before any read."""
    (folder / "clients" / "contrat-dupuis.txt").write_text(
        "Client : Hélène Dupuis.", encoding="utf-8"
    )
    fresh = FileVeil([folder], detector)
    listing = fresh.list(str(folder / "clients"))
    assert "dupuis" not in listing.lower()
