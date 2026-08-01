"""app.py — DEL AI Travel Assistant · Dashboard (Sprint 2).

TIPIS: hanya tata letak + orkestrasi. Logika ada di services/ & components/.
Menjalankan pipeline nb10->11->12 saat Generate ditekan, lalu menampilkan tiap hasil
di tab, termasuk AI Companion (Sprint 2): weather, opportunity, decision, timeline.
"""
from __future__ import annotations

import streamlit as st

from components import (chat_panel, companion_panel, intent_panel, itinerary_panel,
                        recommendation_panel, sidebar, theme)
from services import pipeline
from core import config

st.set_page_config(page_title="TobaAI Travel Assistant", layout="wide")
theme.inject()


def _mode_banner(result) -> None:
    """Banner jujur: tandai bila ada tahap yang memakai data dummy."""
    if result is None:
        return
    if result.any_dummy:
        dummy_stages = [s.name for s in result.stages if s.mode != "real"]
        st.warning(
            "⚠️ Mode demo — sebagian hasil memakai **data contoh** karena artifact/LLM "
            f"belum tersedia: {', '.join(dummy_stages)}. "
            "Logika pipeline tetap berjalan; angka final butuh artifact nyata."
        )
    else:
        st.success("✅ Seluruh tahap memakai pipeline & artifact nyata (nb10→11→12).")


def main() -> None:
    inputs = sidebar.render_sidebar()

    theme.header()

    # jalankan pipeline saat Generate ditekan; simpan di session_state
    if inputs["generate"]:
        # Generate baru -> reset override budget manual
        st.session_state.pop("budget_override", None)
        with st.spinner("Menjalankan pipeline nb10 → nb11 → nb12…"):
            st.session_state["trip"] = pipeline.run_pipeline(
                query_text=inputs["query_text"], budget_idr=inputs["budget_idr"],
                days=inputs["days"], transport=inputs["transport"],
                travel_style=inputs["travel_style"], k=0,
                prefs=inputs["prefs"])
        # simpan input terakhir agar bisa hitung ulang saat user edit budget
        st.session_state["last_inputs"] = inputs
        # mulai sesi chat Adaptif B dari prompt awal
        chat_panel.sync_session_from_inputs(inputs)

    # terapkan override budget bila user menekan "Terapkan" (di tab Travel Plan)
    if st.session_state.get("_apply_budget") and st.session_state.get("last_inputs"):
        st.session_state["_apply_budget"] = False
        li = st.session_state["last_inputs"]
        ov = st.session_state.get("budget_override", {})
        prefs2 = li["prefs"]
        prefs2.lodging_alloc_override = ov.get("lodging")
        prefs2.activities_alloc_override = ov.get("activities")
        with st.spinner("Menghitung ulang dengan alokasi Anda…"):
            st.session_state["trip"] = pipeline.run_pipeline(
                query_text=li["query_text"], budget_idr=li["budget_idr"],
                days=li["days"], transport=li["transport"],
                travel_style=li["travel_style"], k=0, prefs=prefs2)

    trip = st.session_state.get("trip")
    _mode_banner(trip)

    # ---- Slider batas jarak di AREA UTAMA (selalu terlihat) ----------------------
    # User bisa atur kapan saja; menggeser -> hitung ulang dgn batas baru.
    if trip is not None and st.session_state.get("last_inputs"):
        cur = st.session_state.get("max_dist_main", config.MAX_KM_FROM_BASECAMP)
        new_dist = st.slider(
            "🎚️ Batas jarak per tempat (km dari base camp)", 20, 120, int(cur), step=10,
            help="Geser untuk atur seberapa jauh tempat boleh dari base camp. "
                 "Lebih kecil = lebih hemat transport. Tempat yang Anda minta sendiri tetap masuk.")
        if new_dist != cur:
            st.session_state["max_dist_main"] = new_dist
            li = st.session_state["last_inputs"]
            prefs_d = li["prefs"]
            prefs_d.max_distance_km = float(new_dist)
            with st.spinner(f"Menyesuaikan dengan batas {new_dist} km…"):
                st.session_state["trip"] = pipeline.run_pipeline(
                    query_text=li["query_text"], budget_idr=li["budget_idr"],
                    days=li["days"], transport=li["transport"],
                    travel_style=li["travel_style"], k=0, prefs=prefs_d)
            trip = st.session_state["trip"]

    # status tahap (transparansi pipeline)
    if trip is not None:
        with st.expander("Status pipeline", expanded=False):
            for s in trip.stages:
                tag = {"real": "🟢", "dummy": "🟡", "error": "🔴"}.get(s.mode, "⚪")
                st.write(f"{tag} **{s.name}** · {s.mode} · {s.seconds*1000:.0f} ms · {s.detail}")

    # SATU SECTION: jadwal + chat + cuaca (agar user mudah minta perubahan di satu tempat).
    tab_main, tab2, tab3 = st.tabs(
        ["🗺️ Rencana & Asisten", "⭐ Recommendations", "🎯 Intent"])

    with tab_main:
        left, right = st.columns([3, 2], gap="large")
        with left:
            itinerary_panel.render(
                trip.itinerary if trip else None,
                trip.itinerary_meta if trip else {},
                trip.budget if trip else {},
                trip.base_camp if trip else None,
                trip.budget_plan if trip else None,
                trip.gateway if trip else None,
                trip.detected_city if trip else None,
                trip.transport_suggestion if trip else None,
                trip.group_size if trip else None,
                trip.transport if trip else None)
        with right:
            chat_panel.render()
            st.divider()
            st.markdown("#### Prakiraan cuaca")
            companion_panel.render(
                trip if trip else None,
                trip.companion if trip else None,
                trip.weather_error if trip else None)

    with tab2:
        recommendation_panel.render(trip.recommendations if trip else None)
    with tab3:
        intent_panel.render(trip.intent if trip else None)


if __name__ == "__main__":
    main()
