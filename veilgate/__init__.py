"""veilgate: pseudonymize French personal data before it reaches a language model.

In-process use, no server:

    from veilgate import Veil

    veil = Veil()
    masked = veil.mask("Écris à Paul Girard (paul.girard@exemple.fr).")
    # 'Écris à <PERSON_1> (<EMAIL_1>).'  -> send this to any model
    veil.unmask("Bonjour <PERSON_1>,")      # 'Bonjour Paul Girard,'
"""

from __future__ import annotations

import os
import sys

if os.name == "nt" and not getattr(sys, "frozen", False):
    # The Visual C++ runtime installed next to the environment's Python (msvc-runtime): a
    # clean Windows has none of its own, and spaCy does not load without it.
    os.add_dll_directory(sys.prefix)

__all__ = ["Veil"]


def Veil(spacy_model: str = "fr_core_news_md", **detector_options):  # noqa: N802
    """A masking session with its own token table. Options go to `Detector`
    (entities, allow_list, sentence_start, score_threshold, llm)."""
    from .detect import Detector
    from .session import Session

    return Session(Detector(spacy_model=spacy_model, **detector_options))
