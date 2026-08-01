"""components/sidebar.py — input pengguna (prompt-first).

Area utama: HANYA prompt + Generate. Semua field lain masuk "Detail perjalanan (opsional)".
Logika: field detail yang dibiarkan "otomatis/kosong" -> diambil dari PROMPT. Field yang
user ubah -> menimpa prompt. Ini membuat prompt jadi input utama sesungguhnya.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

from ._compat import full_width
from core import config
from core.gateways import GATEWAYS
from core.models import TripPreferences

# sentinel "Otomatis" pada selectbox = ambil dari prompt
_AUTO = "Otomatis"


def render_sidebar() -> dict[str, Any]:
    """Render sidebar prompt-first & kembalikan input. Field 'otomatis' = ambil dari prompt."""
    with st.sidebar:
        st.header("Rencana Perjalanan")

        # ====== AREA UTAMA: hanya prompt ======
        query_text = st.text_area(
            "Ceritakan keinginan Anda",
            value="Saya ingin berlibur ke Danau Toba 1 malam. Budget sekitar Rp500.000. "
                  "Saya berada di Sibolga.",
            height=110,
            help="Tulis bebas: tujuan, budget, durasi, dari mana, berapa orang. "
                 "Sistem menangkap detailnya. Tak perlu isi apa pun di bawah kecuali ingin mengubah.")

        generate = st.button("Generate Trip", type="primary", **full_width())

        # ====== DETAIL (opsional) — menimpa prompt HANYA bila diisi ======
        with st.expander("Detail perjalanan (opsional)"):
            st.caption("Biarkan kosong bila sudah ditulis di prompt. Isi hanya yang ingin Anda tentukan sendiri.")

            # budget: 0 = ikut prompt
            budget_in = st.number_input(
                "Budget (Rp)",
                min_value=0, max_value=10_000_000, value=0, step=50_000)
            budget_override = int(budget_in) if budget_in > 0 else None

            # hari: 0 = ikut prompt
            days_in = st.slider("Jumlah hari", 0, 7, 0,
                                help="Trip tipikal Danau Toba 2-5 hari.")
            days_override = int(days_in) if days_in > 0 else None

            # transport: auto = ikut prompt / rekomendasi sistem
            transport_in = st.selectbox(
                "Transportasi", [_AUTO] + list(config.TRANSPORT_OPTIONS), index=0,
                help="Otomatis: sistem menyarankan sesuai jarak & jumlah orang.")
            transport_override = None if transport_in == _AUTO else transport_in

            travel_style = st.selectbox(
                "Gaya perjalanan", config.TRAVEL_STYLE_OPTIONS, index=1,
                help="Berapa tempat per HARI: Santai 3, Seimbang 5, Padat sebanyak muat.")

            gateway_labels = [_AUTO] + [f"{g.label} — {g.description}" for g in GATEWAYS]
            gateway_sel = st.selectbox(
                "Gerbang masuk kawasan Toba", range(len(gateway_labels)),
                format_func=lambda i: gateway_labels[i], index=0,
                help="Otomatis: sistem pilih gerbang terdekat dari kota asal Anda.")
            gateway_key = None if gateway_sel == 0 else GATEWAYS[gateway_sel - 1].key

            has_lodging = st.radio(
                "Penginapan", ["Belum — carikan saya", "Sudah punya"], index=0) == "Sudah punya"

            lodging_included = st.radio(
                "Budget termasuk penginapan?", ["Ya, termasuk", "Tidak, terpisah"],
                index=0) == "Ya, termasuk"

            meals_per_day = st.slider(
                "Makan berapa kali/hari", 1, 4, 2,
                help="Default 2x (siang & malam). Naikkan bila ingin lebih banyak kuliner.")

            arrival_hour = st.selectbox(
                "Perkiraan tiba di Toba", ["08:00", "10:00", "12:00", "14:00", "16:00"],
                index=3)

            import datetime as _dt
            departure_date = st.date_input(
                "Tanggal berangkat", value=_dt.date.today(), min_value=_dt.date.today(),
                help="Cuaca diambil untuk tanggal ini (ramalan hingga 16 hari ke depan).")

    prefs = TripPreferences(
        gateway_key=gateway_key,      # None = biar sistem deteksi dari prompt
        has_lodging=has_lodging,
        lodging_included_in_budget=lodging_included,
        arrival_hour=arrival_hour,
        meals_per_day=int(meals_per_day),
        departure_date=departure_date.isoformat() if departure_date else None,
        transport_override=transport_override,
    )

    return {
        "query_text": query_text,
        "budget_idr": budget_override,      # None = ambil dari prompt
        "days": days_override,              # None = ambil dari prompt
        "transport": transport_override,    # None = sistem sarankan
        "travel_style": travel_style,
        "prefs": prefs,
        "generate": generate,
    }
