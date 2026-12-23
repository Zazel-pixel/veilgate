"""Label tables that survive a restart, never written in clear."""

import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from veilgate.app import create_app
from veilgate.journal import Journal
from veilgate.session import SessionStore
from veilgate.settings import ensure_token

from .test_app import FakeUpstream, settings

KEY = b"k" * 32
SID = "contrat-dupont"


def store(detector, folder, key=KEY, ttl=86400):
    return SessionStore(detector, ttl=ttl, journal=Journal(folder, key_source=lambda: key))


def test_a_restarted_server_gives_the_same_labels_back(detector, tmp_path):
    before = store(detector, tmp_path).get(SID)
    masked = before.mask("Écris à Paul Girard et à Hélène Dupuis.")
    assert masked == "Écris à <PERSON_1> et à <PERSON_2>."

    after = store(detector, tmp_path).get(SID, create=False)  # a new process
    assert after is not None and after.generation == before.generation
    assert after.unmask("<PERSON_2> a signé.") == "Hélène Dupuis a signé."
    # A surname alone and a new name are masked as they would have been without a restart.
    assert after.mask("Le dossier Dupuis.") == before.mask("Le dossier Dupuis.")
    assert after.mask("Et Marc Lefebvre ?") == "Et <PERSON_3> ?"


def test_a_pasted_label_stays_reserved_after_a_restart(detector, tmp_path):
    s = store(detector, tmp_path).get(SID)
    assert s.mask("Réponse : <PERSON_1> a écrit à Paul Girard.").endswith("<PERSON_2>.")
    again = store(detector, tmp_path).get(SID, create=False)
    assert again.mask("Et Marc Lefebvre ?") == "Et <PERSON_3> ?"


def test_no_value_is_written_in_clear(detector, tmp_path):
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard (paul.girard@exemple.fr).")
    (file,) = tmp_path.glob("*.bin")
    data = file.read_bytes()
    for clear in (b"Girard", b"paul.girard", b"PERSON", SID.encode(), b"dupont"):
        assert clear not in data
    assert SID not in file.name


@pytest.mark.parametrize("where", [10, -5])
def test_a_tampered_file_is_refused_and_removed(detector, tmp_path, where):
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard.")
    (file,) = tmp_path.glob("*.bin")
    data = bytearray(file.read_bytes())
    data[where] ^= 1
    file.write_bytes(bytes(data))
    assert store(detector, tmp_path).get(SID, create=False) is None
    assert not file.exists()


def test_a_file_moved_to_another_session_is_refused(detector, tmp_path):
    j = Journal(tmp_path, key_source=lambda: KEY)
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard.")
    os.replace(tmp_path / f"{j.file_id(SID)}.bin", tmp_path / f"{j.file_id('autre-conv')}.bin")
    assert store(detector, tmp_path).get("autre-conv", create=False) is None


def test_another_key_cannot_read_it(detector, tmp_path):
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard.")
    assert store(detector, tmp_path, key=b"x" * 32).get(SID, create=False) is None


def test_without_a_keystore_nothing_is_written(detector, tmp_path):
    store(detector, tmp_path, key=None).get(SID).mask("Écris à Paul Girard.")
    assert list(tmp_path.glob("*")) == []
    assert store(detector, tmp_path, key=None).get(SID, create=False) is None


def test_a_record_cut_by_a_crash_is_dropped_not_misread(detector, tmp_path):
    s = store(detector, tmp_path).get(SID)
    s.mask("Écris à Paul Girard.")
    (file,) = tmp_path.glob("*.bin")
    whole = file.stat().st_size
    s.mask("Et Hélène Dupuis.")
    with file.open("r+b") as f:
        f.truncate(file.stat().st_size - 3)  # the second write never finished
    again = store(detector, tmp_path).get(SID, create=False)
    assert again.unmask("<PERSON_1>") == "Paul Girard"
    assert file.stat().st_size == whole  # the cut record is gone, appends stay readable
    again.mask("Et Marc Lefebvre.")
    assert store(detector, tmp_path).get(SID, create=False).unmask("<PERSON_2>") == "Marc Lefebvre"


def test_dropping_a_session_deletes_its_file_even_after_a_restart(detector, tmp_path):
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard.")
    assert store(detector, tmp_path).drop(SID) is False  # not in memory, file still removed
    assert list(tmp_path.glob("*.bin")) == []


def test_old_files_are_swept_at_start_up(detector, tmp_path):
    store(detector, tmp_path).get(SID).mask("Écris à Paul Girard.")
    (file,) = tmp_path.glob("*.bin")
    old = time.time() - 2 * 86400
    os.utime(file, (old, old))
    store(detector, tmp_path)
    assert not file.exists()


def test_http_clients_keep_their_conversation_across_a_restart():
    def app():
        return create_app(settings(), transport=httpx.MockTransport(FakeUpstream()))

    auth = {"x-veilgate-token": ensure_token()}
    with TestClient(app(), headers=auth) as c:
        first = c.post("/veil/mask", json={"session": SID, "texts": ["Écris à Paul Girard."]})
        gen = first.json()["generation"]
        assert c.get("/healthz").json()["journal"] == "on"
    with TestClient(app(), headers=auth) as c:  # the server restarted
        r = c.post(
            "/veil/unmask",
            json={"session": SID, "texts": ["<PERSON_1>"], "generation": gen, "strict": True},
        )
    assert r.status_code == 200 and r.json()["texts"] == ["Paul Girard"]
