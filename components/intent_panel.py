"""components/intent_panel.py — Tab 3: hasil Intent Understanding (nb10)."""
from __future__ import annotations

import streamlit as st

from core.models import RecommendationQuery


def render(intent: RecommendationQuery | None) -> None:
    """Tampilkan RecommendationQuery terstruktur secara ramah-baca."""
    st.subheader("Intent — hasil pemahaman bahasa natural")
    if intent is None:
        st.info("Belum ada. Tekan **Generate Trip**.")
        return

    st.caption("Kalimat Anda diurai menjadi kueri terstruktur berikut (input untuk mesin rekomendasi).")

    col1, col2 = st.columns(2)
    with col1:
        st.metric("Kota asal", intent.origin_city or "—")
        st.metric("Jarak maks (km)", f"{intent.max_distance_km:.0f}" if intent.max_distance_km else "—")
        st.metric("Budget (Rp)", f"{intent.budget_idr:,}" if intent.budget_idr else "—")
    with col2:
        st.metric("Top-K", intent.k)
        st.metric("Tipe diminta", ", ".join(intent.include_types) if intent.include_types else "semua")
        st.metric("Kabupaten dikecualikan",
                  ", ".join(intent.exclude_kabupaten) if intent.exclude_kabupaten else "—")

    st.markdown("**Preferensi aspek**")
    if intent.aspect_prefs:
        for asp, w in intent.aspect_prefs.items():
            st.progress(min(1.0, float(w)), text=f"{asp} · bobot {w:.1f}")
    else:
        st.write("—")

    with st.expander("Lihat objek mentah (RecommendationQuery)"):
        st.json({
            "origin_id": intent.origin_id, "origin_city": intent.origin_city,
            "max_distance_km": intent.max_distance_km, "budget_idr": intent.budget_idr,
            "aspect_prefs": intent.aspect_prefs, "include_types": intent.include_types,
            "exclude_ids": intent.exclude_ids, "exclude_kabupaten": intent.exclude_kabupaten,
            "k": intent.k,
        })
