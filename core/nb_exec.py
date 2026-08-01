"""core/nb_exec.py — muat namespace notebook (.ipynb) tanpa mengubahnya.

Notebook 11/12 memuat artifact-nya SENDIRI via path relatif '../data'. Agar setia pada
perilaku asli (dan tak bergantung suntikan global yang bisa ditimpa sel load notebook),
kita jalankan notebook dengan CWD diarahkan ke folder 'notebooks' sehingga '../data'
menunjuk ke lokasi artifact yang benar. Notebook asli tidak diubah.
"""
from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stdout, chdir
from pathlib import Path
from typing import Any

NB_DIR = Path(os.environ.get("DEL_NB_DIR", "../notebooks")).resolve()
# folder yang menjadi CWD saat eksekusi notebook (agar '../data' benar).
# default: parent dari lokasi artifact. Override via DEL_NB_CWD.
_DATA_DIR = Path(os.environ.get("DEL_DATA_DIR", "../data")).resolve()
NB_CWD = Path(os.environ.get("DEL_NB_CWD", str(_DATA_DIR.parent / "notebooks"))).resolve()


def _find_notebook(prefix: str) -> Path | None:
    if not NB_DIR.exists():
        return None
    for p in sorted(NB_DIR.glob(f"{prefix}*.ipynb")):
        return p
    return None


def load_namespace(prefix: str, stop_markers: tuple[str, ...],
                   pre_globals: dict[str, Any] | None = None) -> dict[str, Any]:
    """Eksekusi sel kode notebook sampai (belum termasuk) sel ber-stop_marker.

    Dijalankan dengan CWD = NB_CWD agar path relatif '../data' di notebook menunjuk
    ke artifact nyata. Notebook memuat artifact-nya sendiri (setia perilaku asli).
    """
    nb_path = _find_notebook(prefix)
    if nb_path is None:
        raise FileNotFoundError(f"notebook {prefix}* tak ditemukan di {NB_DIR}")

    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    g: dict[str, Any] = {"__name__": "__main__"}
    if pre_globals:
        g.update(pre_globals)

    buf = io.StringIO()
    cwd_target = NB_CWD if NB_CWD.exists() else Path.cwd()
    with chdir(cwd_target):
        for cell in nb["cells"]:
            if cell["cell_type"] != "code":
                continue
            src = "".join(cell["source"])
            if any(m in src for m in stop_markers):
                break
            with redirect_stdout(buf):
                exec(compile(src, f"<{prefix}>", "exec"), g)  # noqa: S102
    return g
