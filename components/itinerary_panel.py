"""components/itinerary_panel.py — Tab 1: rencana perjalanan per hari (nb12)."""
from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from core.costing import format_idr_short
from ._compat import full_width

_TYPE_ICON = {"attraction": "📍", "restaurant": "🍽️", "lodging": "🏨"}


def render(itin: pd.DataFrame | None, meta: dict[str, Any],
           budget: dict[str, Any] | None = None,
           base_camp: dict[str, Any] | None = None,
           budget_plan: Any = None, gateway: Any = None,
           detected_city: dict | None = None,
           transport_suggestion: dict | None = None,
           group_size: int | None = None,
           transport: dict | None = None) -> None:
    """Tampilkan itinerary per hari + gerbang, base camp, pembagian budget adaptif."""
    st.subheader("Rencana Perjalanan")
    if itin is None or len(itin) == 0:
        st.info("Belum ada. Tekan **Generate Trip**.")
        return

    budget = budget or {}

    # ---- kota asal terdeteksi dari prompt + saran transport ----
    if detected_city is not None:
        msg = (f"📍 Terdeteksi Anda berangkat dari **{detected_city['city']}** — "
               f"gerbang masuk terdekat: **{detected_city['gateway_key'].title()}** "
               f"(~{detected_city['distance_km']:.0f} km).")
        if transport_suggestion is not None:
            msg += f" Transport disarankan: **{transport_suggestion['recommended']}**."
        st.info(msg)
    if meta.get("destination_kabupaten"):
        st.info(f"🎯 Fokus tujuan: **{meta['destination_kabupaten']}** "
                "(rekomendasi difokuskan ke area ini sesuai permintaan Anda).")

    # ---- gerbang & base camp ----
    if gateway is not None or base_camp is not None:
        g1, g2 = st.columns(2)
        if gateway is not None:
            g1.markdown(f"**🚪 Gerbang masuk:** {gateway.label}  \n"
                        f"<span style='color:gray;font-size:0.85em'>{gateway.description}</span>",
                        unsafe_allow_html=True)
        if base_camp is not None:
            price = base_camp.get("price_per_night")
            price_txt = f"Rp {price:,}/malam" if price else "harga tak tersedia"
            dist = base_camp.get("distance_from_gateway_km")
            dist_txt = f" · {dist} km dari gerbang" if dist is not None else ""
            g2.markdown(f"**🏨 Base camp:** {base_camp['entity_id']}  \n"
                        f"<span style='color:gray;font-size:0.85em'>{price_txt}{dist_txt}</span>",
                        unsafe_allow_html=True)
        st.divider()

    # ---- pembagian budget adaptif ----
    if budget_plan is not None:
        if getattr(budget_plan, "insufficient", False):
            st.error(f"⚠️ {budget_plan.note}")
            opts = getattr(budget_plan, "options", [])
            if opts:
                st.markdown("**Pilihan Anda:**")
                for o in opts:
                    st.write(f"  • {o}")
        else:
            st.markdown("**Pembagian budget**")
            p1, p2, p3 = st.columns(3)
            # penginapan: bila terpisah, tampilkan dari base camp (bukan Rp0 misterius)
            lodging_sep = getattr(budget_plan, "lodging_alloc", 0) == 0 and base_camp is not None
            if lodging_sep and base_camp.get("price_per_night"):
                nights = max(1, getattr(budget_plan, "nights", 1))
                lodge_total = base_camp["price_per_night"] * nights
                p1.metric("Penginapan*", f"Rp {lodge_total:,}",
                          help="Di luar budget aktivitas (Anda pilih 'terpisah').")
            else:
                p1.metric("Penginapan", f"Rp {budget_plan.lodging_alloc:,}")
            p2.metric("Makan", f"Rp {budget_plan.meals_alloc:,}")
            p3.metric("Aktivitas", f"Rp {budget_plan.activities_alloc:,}")
            if lodging_sep and base_camp is not None:
                st.caption("*Penginapan dihitung terpisah dari budget di atas.")
            if budget_plan.imbalanced:
                st.warning(f"ℹ️ {budget_plan.note}")
            elif getattr(budget_plan, "note", "") and getattr(budget_plan, "tier", "") in ("ketat", "longgar"):
                st.info(f"ℹ️ {budget_plan.note}")

            # peringatan konsistensi: estimasi itinerary vs alokasi aktivitas
            est_activity = budget.get("total_cost")
            alloc_activity = getattr(budget_plan, "activities_alloc", None)
            if est_activity is not None and alloc_activity and est_activity > alloc_activity:
                st.warning(
                    f"ℹ️ Estimasi biaya aktivitas & makan di itinerary ini "
                    f"(Rp {est_activity:,}) melebihi alokasi aktivitas "
                    f"(Rp {alloc_activity:,}). Pertimbangkan kurangi stop atau naikkan budget.")

            # ---- editor alokasi budget (user ikut mengatur) ----
            if not getattr(budget_plan, "insufficient", False):
                _render_budget_editor(budget_plan)

    # ringkasan
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total stop", meta.get("jumlah_stop", len(itin)))
    c2.metric("Total jarak", f"{meta.get('total_distance_km', 0):.0f} km")
    c3.metric("Hari", int(itin["day"].nunique()))
    c4.metric("Penyeberangan", meta.get("jumlah_ferry", 0))

    # ---- ringkasan budget ----
    total_cost = budget.get("total_cost")
    if total_cost is not None:
        b1, b2, b3 = st.columns(3)
        b1.metric("Estimasi biaya", format_idr_short(total_cost))
        if budget.get("budget") is not None:
            b2.metric("Budget", format_idr_short(budget['budget']))
            remaining = budget.get("remaining", 0)
            b3.metric("Sisa budget", format_idr_short(remaining),
                      delta=None, delta_color="normal")
            if budget.get("over_budget"):
                # peringatan jujur: sebutkan penyebab utama + saran konkret (Solusi 2)
                tcost = budget.get("transport_cost", 0)
                total = total_cost or 1
                reasons = []
                nferry = (transport or {}).get("n_ferry", 0)
                if tcost and tcost / total > 0.45:
                    reasons.append(f"ongkos transport {format_idr_short(tcost)} "
                                   f"({int(tcost / total * 100)}% dari total)")
                if nferry:
                    reasons.append(f"{nferry} penyeberangan feri")
                why = (" Penyebab utama: " + ", ".join(reasons) + ".") if reasons else ""
                st.error(f"⚠️ Estimasi {format_idr_short(total_cost)} melebihi budget "
                         f"sebesar {format_idr_short(abs(remaining))}.{why}")
                tips = []
                if nferry >= 2:
                    tips.append("hindari feri (rute lewat darat)")
                tips.append("kurangi hari atau pilih tempat yang lebih berdekatan")
                st.info("💡 Saran: " + "; ".join(tips) + ". Anda bisa minta langsung lewat "
                        "**Chat AI**, mis. *hindari feri*, *cukup 2 hari*, atau *ganti ke motor*.")
            elif remaining > 0 and total_cost > 0 and remaining > total_cost * 3:
                # sisa sangat besar: jujur jelaskan (wisata Toba murah), sarankan penggunaan
                st.success(
                    f"💡 Banyak destinasi Danau Toba gratis/murah, jadi tersisa "
                    f"{format_idr_short(remaining)} dari budget Anda. Bisa untuk: upgrade "
                    "penginapan, kuliner khas lebih banyak, oleh-oleh, atau tabungan tak terduga.")
        # rincian: wisata/kuliner + penginapan + transport (cocok dgn itinerary)
        lodging_cost = budget.get("lodging_cost", 0)
        stops_cost = budget.get("stops_cost", total_cost)
        transport_cost = budget.get("transport_cost", 0)
        parts = [f"wisata & kuliner {format_idr_short(stops_cost)}"]
        if lodging_cost:
            parts.append(f"penginapan {format_idr_short(lodging_cost)}")
        if transport_cost:
            if transport and transport.get("total_min") is not None:
                parts.append(f"transport ~{format_idr_short(transport['total_min'])}"
                             f"-{format_idr_short(transport['total_max'])}")
            else:
                parts.append(f"transport {format_idr_short(transport_cost)}")
        st.caption("Rincian estimasi: " + " + ".join(parts)
                   + f" = {format_idr_short(total_cost)}"
                   + (" (transport pakai titik tengah)." if transport_cost else "."))
        if transport and transport.get("assumptions"):
            st.caption("ℹ️ " + " ".join(transport["assumptions"]))
        if budget.get("n_assumed", 0) > 0:
            st.caption(f"ℹ️ {budget['n_assumed']} stop memakai perkiraan biaya default "
                       "(data harga tak tersedia). Estimasi bersifat kasar.")

    dropped = meta.get("dropped_entities", [])
    if dropped:
        st.warning(f"{len(dropped)} destinasi tak masuk jadwal (kapasitas waktu). "
                   "Tambah hari untuk memuat lebih banyak.")

    # pesan jujur bila gaya perjalanan membatasi jumlah stop
    style_dropped = meta.get("style_dropped", 0)
    if style_dropped > 0:
        style = meta.get("travel_style", "")
        st.info(f"ℹ️ Gaya **{style}** membatasi jumlah tempat per hari, jadi {style_dropped} "
                "rekomendasi lain tak dijadwalkan. Pilih **Padat** atau tambah hari untuk memuat lebih banyak.")

    # per hari — tiap stop sebagai kartu bersih
    from core import cities as _c
    n_days = itin["day"].nunique()
    for day in sorted(itin["day"].unique()):
        grp = itin[itin["day"] == day].sort_values("order")
        st.markdown(f"### Hari {day}")
        for _, r in grp.iterrows():
            icon = _TYPE_ICON.get(r["entity_type"], "•")
            ferry = " ⛴️" if r.get("requires_ferry") else ""
            wait = r.get("ferry_wait_min", 0) or 0
            wait_txt = f" · tunggu feri {wait:.0f}m" if wait else ""
            travel = r.get("travel_minutes", 0) or 0
            dist = r.get("travel_distance_km", 0) or 0
            cost = r.get("est_cost_idr", None)
            assumed = r.get("cost_assumed", False)
            cost_label = ""
            if cost is not None:
                mark = "~" if assumed else ""
                cost_label = "gratis" if cost == 0 else f"{mark}Rp {int(cost):,}"
            # baris transport + ongkos leg
            trans_line = ""
            if dist > 0:
                leg = _c.transport_options_for_leg(
                    dist, bool(r.get("requires_ferry")), group_size)
                ongkos = r.get("transport_cost_idr", None)
                ongkos_txt = ""
                if ongkos is not None and ongkos > 0:
                    lab = "feri" if r.get("requires_ferry") else "ongkos"
                    ongkos_txt = f" · {lab} ~Rp {int(ongkos):,}"
                trans_line = (f"🚗 {leg['primary']} · {travel:.0f} mnt · {dist:.0f} km"
                              f"{wait_txt}{ongkos_txt}")
            right = f"<b>💰 {cost_label}</b>" if cost_label else ""
            st.markdown(
                f"<div class='toba-card' style='display:flex;justify-content:space-between;"
                f"align-items:flex-start;gap:12px;margin:6px 0'>"
                f"<div><span class='toba-dim'>{r['arrive_time']}</span> &nbsp; "
                f"{icon} <b>{r['display_name']}</b><br>"
                f"<span class='toba-dim'>{r['entity_type']} · {r.get('kabupaten','')}{ferry}</span>"
                f"{('<br><span class=\"toba-dim\">'+trans_line+'</span>') if trans_line else ''}"
                f"</div><div style='text-align:right;white-space:nowrap'>{right}</div></div>",
                unsafe_allow_html=True)
        # base camp: menginap akhir tiap hari kecuali hari terakhir
        if base_camp is not None and day < n_days:
            price = base_camp.get("price_per_night")
            price_txt = f"Rp {int(price):,}/malam" if price else "harga tak tersedia"
            st.markdown(
                f"<div class='toba-card' style='display:flex;justify-content:space-between;"
                f"align-items:center;gap:12px;margin:6px 0;border-left-color:var(--toba-primary)'>"
                f"<div>🌙 <b>Menginap: {base_camp.get('display_name', base_camp['entity_id'])}</b>"
                f"<br><span class='toba-dim'>base camp · {base_camp.get('kabupaten','')}</span></div>"
                f"<div style='text-align:right;white-space:nowrap'><b>💰 {price_txt}</b></div></div>",
                unsafe_allow_html=True)



def _render_budget_editor(budget_plan) -> None:
    """Editor alokasi budget: user geser slider penginapan vs aktivitas, lalu terapkan.

    Makan tetap (kebutuhan pasti). User membagi (total - makan) antara penginapan &
    aktivitas. Menekan 'Terapkan' memicu pipeline hitung ulang di app.py.
    """
    total = budget_plan.total
    meals = budget_plan.meals_alloc
    divisible = max(0, total - meals)
    if divisible <= 0:
        return

    with st.expander("✏️ Atur sendiri pembagian budget", expanded=False):
        st.caption(f"Total Rp {total:,} − makan Rp {meals:,} = Rp {divisible:,} "
                   "untuk dibagi antara penginapan & aktivitas. Geser lalu tekan Terapkan.")
        # nilai awal slider = alokasi saat ini
        cur_lodging = min(budget_plan.lodging_alloc, divisible)
        lodging_val = st.slider(
            "Penginapan (Rp)", min_value=0, max_value=int(divisible),
            value=int(cur_lodging), step=10_000,
            help="Sisanya otomatis untuk aktivitas.")
        activities_val = divisible - lodging_val
        cc = st.columns(2)
        cc[0].metric("Penginapan", f"Rp {lodging_val:,}")
        cc[1].metric("Aktivitas", f"Rp {activities_val:,}")
        if lodging_val == 0 and budget_plan.nights > 0:
            st.caption("⚠️ Penginapan Rp0 — pastikan Anda sudah punya tempat menginap.")

        if st.button("Terapkan & hitung ulang", type="primary", **full_width()):
            st.session_state["budget_override"] = {
                "lodging": int(lodging_val), "activities": int(activities_val)}
            st.session_state["_apply_budget"] = True
            st.rerun()
