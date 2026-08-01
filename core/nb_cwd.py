"""core/nb_cwd.py — context manager CWD untuk eksekusi notebook.

Notebook mendefinisikan fungsi yang membaca artifact via path relatif '../data' SAAT
DIPANGGIL (bukan saat load). Maka pemanggilan fungsi itu pun harus di dalam CWD yang benar.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

_DATA_DIR = Path(os.environ.get("DEL_DATA_DIR", "../data")).resolve()
NB_CWD = Path(os.environ.get("DEL_NB_CWD", str(_DATA_DIR.parent / "notebooks"))).resolve()


@contextmanager
def notebook_cwd():
    """Jalankan blok dengan CWD = folder notebook (agar '../data' benar)."""
    prev = Path.cwd()
    target = NB_CWD if NB_CWD.exists() else prev
    try:
        os.chdir(target)
        yield
    finally:
        os.chdir(prev)
