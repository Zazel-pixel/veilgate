import os

import pytest

from veilgate.detect import Detector

SPACY_MODEL = os.environ.get("VEILGATE_SPACY_MODEL", "fr_core_news_md")


@pytest.fixture(scope="session")
def detector() -> Detector:
    return Detector(spacy_model=SPACY_MODEL)


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory, monkeypatch):
    """No test reads this machine's policy or the developer's own veilgate folder."""
    home = tmp_path_factory.mktemp("config")
    monkeypatch.setattr("veilgate.settings.policy_path", lambda: home / "no-policy.toml")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


@pytest.fixture(autouse=True)
def no_real_keystore(monkeypatch):
    """No test reads or writes this machine's keystore: the journal gets a fixed key."""
    monkeypatch.setattr("veilgate.journal.keystore_key", lambda: b"k" * 32)
    monkeypatch.setattr("veilgate.journal.forget_key", lambda: None)
