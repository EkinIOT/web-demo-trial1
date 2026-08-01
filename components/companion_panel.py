"""components/companion_panel.py — Tab 4: AI Companion (Sprint 2).

Memanggil mesin companion (weather → opportunity → decision → explanation) dan
menampilkan: status keputusan, timeline perjalanan, opportunity, budget per-stop.
Weather nyata via Open-Meteo (raise error jelas bila gagal — tanpa dummy).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from core.costing import format_idr_short

_LEVEL_COLOR = {0: "🟢", 1: "🔵", 2: "🟡", 3: "🟠", 4: "🔴"}
_TYPE_ICON = {"attraction": "📍", "restaurant": "🍽️", "lodging": "🏨"}
_OPP_ICON = {"coffee_shop": "☕", "hidden_gem": "💎", "scenic_view": "🌄",
             "local_market": "🛍️", "photo_spot": "📸"}


def render(trip: Any, companion_result: Any = None,
           weather_error: str | None = None) -> None:
    """Tampilkan companion. trip = TripResult; companion_result = CompanionResult|None."""
    st.subheader("AI Companion")

    if trip is None or trip.itinerary is None or len(trip.itinerary) == 0:
        st.info("Belum ada perjalanan. Buat rencana di **Travel Plan** dulu (tekan Generate Trip).")
        return

    # weather error (jujur, tanpa dummy)
    if weather_error:
        st.error(f"⚠️ Gagal mengambil cuaca: {weather_error}")
        st.caption("Companion tetap menampilkan timeline & opportunity, tanpa analisis cuaca.")

    # weather note (tanggal di luar jangkauan ramalan — jujur, bukan angka karangan)
    if companion_result is not None and getattr(companion_result, "weather_note", None):
        st.info(f"🗓️ {companion_result.weather_note}")
        st.caption("Timeline & peluang tetap tersedia. Cek ulang cuaca mendekati tanggal perjalanan.")

    # ---- status keputusan companion ----
    if companion_result is not None:
        d = companion_result.decision
        ex = companion_result.explanation
        icon = _LEVEL_COLOR.get(int(d.level), "•")
        st.markdown(f"### {icon} {ex['header']}")
        st.write(ex["summary"])
        if ex.get("reasons"):
            with st.expander("Mengapa?", expanded=int(d.level) >= 2):
                for r in ex["reasons"]:
                    st.write(f"• {r}")

    st.divider()

    # ---- timeline perjalanan ----
    st.markdown("### 🕐 Timeline Perjalanan")
    _render_timeline(trip.itinerary, companion_result)

    # ---- opportunity ----
    if companion_result is not None and companion_result.opportunities:
        st.divider()
        st.markdown("### ✨ Peluang di Sekitar Anda")
        st.caption("Hanya muncul bila searah, muat waktu & budget. Opsional — tak mengganggu rencana.")
        for oe in companion_result.opportunity_explanations:
            icon = _OPP_ICON.get(oe.get("opp_type", ""), "✨")
            with st.container():
                st.markdown(f"**{icon} {oe['header'].replace('Peluang: ', '')}**")
                st.caption(oe["summary"])
                cols = st.columns([3, 1])
                with cols[0]:
                    for r in oe["reasons"]:
                        st.write(f"  • {r}")


def _render_timeline(itin: pd.DataFrame, companion_result: Any) -> None:
    """Timeline vertikal dgn waktu, weather risk, dan biaya per stop."""
    weather = companion_result.weather_by_stop if companion_result else {}
    running_cost = 0
    for day in sorted(itin["day"].unique()):
        st.markdown(f"**Hari {day}**")
        grp = itin[itin["day"] == day].sort_values("order")
        for _, r in grp.iterrows():
            eid = r["entity_id"]
            icon = _TYPE_ICON.get(r["entity_type"], "•")
            risk = weather.get(eid)
            # penanda cuaca
            wtag = ""
            if risk is not None:
                if risk >= 0.5:
                    wtag = f" 🌧️ risiko hujan {risk:.0%}"
                elif risk >= 0.3:
                    wtag = f" ☁️ {risk:.0%}"
            cost = r.get("est_cost_idr", 0) or 0
            running_cost += cost
            cost_txt = "gratis" if cost == 0 else format_idr_short(cost)

            c1, c2 = st.columns([1, 5])
            c1.markdown(f"**{r['arrive_time']}**")
            c2.markdown(
                f"{icon} **{r['display_name']}**{wtag}  \n"
                f"<span style='color:gray;font-size:0.85em'>{r['entity_type']} · "
                f"{cost_txt} · total berjalan {format_idr_short(running_cost)}</span>",
                unsafe_allow_html=True)
        st.write("")
