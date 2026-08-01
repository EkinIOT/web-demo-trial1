"""components/recommendation_panel.py — Tab 2: Top-K rekomendasi (nb11)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from ._compat import full_width


def render(reco: pd.DataFrame | None) -> None:
    """Tampilkan tabel Top-K + alasan (explainability nb11)."""
    st.subheader("Rekomendasi — Top-K destinasi")
    if reco is None or len(reco) == 0:
        st.info("Belum ada. Tekan **Generate Trip**.")
        return

    st.caption("Skor deterministik dari mesin rekomendasi. Setiap baris punya alasan yang dapat dijelaskan.")

    show_cols = ["rank", "display_name", "entity_type", "kabupaten",
                 "final_score", "distance_km", "requires_ferry"]
    show_cols = [c for c in show_cols if c in reco.columns]
    table = reco[show_cols].copy()
    if "final_score" in table:
        table["final_score"] = table["final_score"].map(lambda x: f"{x:.3f}")
    if "distance_km" in table:
        table["distance_km"] = table["distance_km"].map(
            lambda x: f"{x:.0f} km" if pd.notna(x) else "—")
    if "requires_ferry" in table:
        table["requires_ferry"] = table["requires_ferry"].map(lambda x: "⛴️" if x else "")
    table = table.rename(columns={
        "rank": "#", "display_name": "Destinasi", "entity_type": "Tipe",
        "kabupaten": "Kabupaten", "final_score": "Skor", "distance_km": "Jarak",
        "requires_ferry": "Ferry"})
    st.dataframe(table, hide_index=True, **full_width())

    st.markdown("**Alasan rekomendasi**")
    for _, r in reco.iterrows():
        reasons = r.get("reasons", [])
        if not isinstance(reasons, (list, tuple)):
            reasons = [str(reasons)]
        with st.expander(f"#{r['rank']} · {r['display_name']}"):
            for reason in reasons:
                st.write(f"- {reason}")
