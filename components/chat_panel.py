"""components/chat_panel.py — panel chat Adaptif B.

Kotak percakapan tempat user MENGUBAH preferensi lewat kalimat ("ganti ke motor",
"tambah semalam", "hindari ferry", "jangan ke Samosir", "tambahkan Huta Ginjang").
Alur tiap pesan:
  1. services.conversation.apply_message -> deteksi perubahan preferensi.
  2. bila ada perubahan -> jalankan ulang services.pipeline.run_pipeline.
  3. tampilkan balasan: apa yang berubah + ringkasan trip terbaru.

State disimpan di st.session_state["chat_session"] (TripSession) & ["chat_log"].
Panel ini tak menghitung apa pun sendiri; ia hanya menjembatani percakapan -> pipeline.
"""
from __future__ import annotations

import streamlit as st

from ._compat import full_width
from services import conversation as conv
from services import pipeline as pl


def _entity_core():
    """Ambil entity_core dari artifact (untuk resolusi nama tempat). None bila dummy."""
    try:
        from core import loaders
        art = loaders.load_all()
        if art is not None and "entity_core" in art and len(art["entity_core"]):
            return art["entity_core"]
    except Exception:
        pass
    return None


def _rerun_from_session(session: conv.TripSession):
    """Jalankan ulang pipeline dari state percakapan terkini."""
    kw = conv.to_pipeline_kwargs(session)
    run = kw["run"]
    with st.spinner("Memperbarui itinerary…"):
        st.session_state["trip"] = pl.run_pipeline(
            query_text=run["query_text"], budget_idr=run["budget_idr"],
            days=run["days"], transport=run["transport"],
            travel_style=run["travel_style"], k=0, prefs=kw["prefs"])


def sync_session_from_inputs(inputs: dict) -> None:
    """Dipanggil saat Generate ditekan: mulai sesi chat baru dari prompt awal."""
    ec = _entity_core()
    st.session_state["chat_session"] = conv.start_session(inputs["query_text"], ec)
    st.session_state["chat_log"] = []


def render() -> None:
    """Render panel chat Adaptif B (dipakai di dalam tab)."""
    st.markdown("#### Ubah rencana lewat obrolan")
    st.caption(
        "Ketik perubahan yang Anda mau, contoh: *ganti ke motor*, *tambah semalam*, "
        "*hindari ferry*, *jangan ke Samosir*, *budget jadi 800rb*, *yang santai aja*.")

    session: conv.TripSession | None = st.session_state.get("chat_session")
    if session is None:
        st.info("Tekan **Generate Trip** dulu untuk memulai. Setelah itu Anda bisa "
                "menyesuaikan rencana lewat obrolan di sini.")
        return

    # ringkasan preferensi efektif saat ini
    with st.container():
        st.markdown(
            f"<div class='toba-card'><b>Preferensi saat ini</b><br>"
            f"<span class='toba-dim'>{conv.summarize(session)}</span></div>",
            unsafe_allow_html=True)

    # riwayat obrolan
    for who, msg in st.session_state.get("chat_log", []):
        with st.chat_message("user" if who == "user" else "assistant"):
            st.markdown(msg)

    # input chat
    user_msg = st.chat_input("Tulis perubahan yang Anda inginkan…")
    if user_msg:
        ec = _entity_core()
        # ---- cek dulu: permintaan GANTI STOP spesifik ("jam 15.31 jadi bukit terdekat") ----
        swap = conv.detect_stop_swap(user_msg)
        swap_done = False
        if swap is not None:
            trip = st.session_state.get("trip")
            from core import loaders as _ld
            art = _ld.load_all()
            if trip is not None and trip.itinerary is not None:
                res = conv.resolve_stop_swap(
                    swap, trip.itinerary, trip.recommendations,
                    art["matrix"] if art else None, ec)
                if res:
                    # terapkan: buang lama (avoid_places pakai NAMA agar cocok filter pipeline),
                    # tambah baru (must-visit pakai ID). 
                    rem_name = str(res["remove_name"]).lower()
                    if rem_name not in session.trip.avoid_places:
                        session.trip.avoid_places.append(rem_name)
                    if res["add_id"] not in session.trip.must_visit_ids:
                        session.trip.must_visit_ids.append(res["add_id"])
                    st.session_state["chat_session"] = session
                    st.session_state.setdefault("chat_log", []).append(("user", user_msg))
                    reply = (f"**Jadwal diubah:**\n- Mengganti *{res['remove_name']}* "
                             f"dengan *{res['add_name']}* ({res['reason']}).")
                    st.session_state["chat_log"].append(("assistant", reply))
                    _rerun_from_session(session)
                    swap_done = True
                    st.rerun()
                else:
                    st.session_state.setdefault("chat_log", []).append(("user", user_msg))
                    st.session_state["chat_log"].append((
                        "assistant", "Saya paham Anda ingin mengganti satu tempat, tapi belum "
                        "menemukan pengganti yang cocok di dekatnya. Coba sebutkan jenis lain "
                        "(mis. *jadi pantai terdekat* atau *jadi museum*)."))
                    swap_done = True
                    st.rerun()

        if not swap_done:
            session, changes = conv.apply_message(session, user_msg, ec)
            st.session_state["chat_session"] = session
            st.session_state.setdefault("chat_log", []).append(("user", user_msg))

            if changes:
                reply = "**Perubahan diterapkan:**\n" + "\n".join(f"- {c}" for c in changes)
                reply += f"\n\n_Preferensi kini:_ {conv.summarize(session)}"
                st.session_state["chat_log"].append(("assistant", reply))
                _rerun_from_session(session)
            else:
                st.session_state["chat_log"].append(
                    ("assistant", "Saya belum menangkap perubahan yang jelas. Coba mis. "
                     "*ganti ke mobil*, *tambah 1 malam*, *hindari ferry*, atau "
                     "*ubah jam 15.00 jadi bukit terdekat*."))
            st.rerun()

    # tombol reset ke prompt awal
    if st.button("Reset ke rencana awal", **full_width()):
        li = st.session_state.get("last_inputs")
        if li:
            sync_session_from_inputs(li)
            _rerun_from_session(st.session_state["chat_session"])
            st.rerun()
