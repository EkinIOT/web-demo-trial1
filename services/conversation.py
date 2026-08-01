"""services/conversation.py — Lapisan percakapan adaptif (Adaptif B).

Menyimpan STATE trip aktif, lalu menerima pesan lanjutan bahasa natural untuk MENGUBAH
preferensi ("ganti transport jadi motor", "tambah semalam", "hindari ferry", "jangan ke
Samosir", "budget naik jadi 800rb", "tambahkan Huta Ginjang"). Setiap perubahan:
  1. dideteksi deterministik (tanpa LLM),
  2. diterapkan ke state efektif,
  3. dilaporkan sebagai "apa yang berubah" (untuk dijelaskan ke user).

Layer ini TIDAK menghitung ulang rekomendasi/itinerary sendiri. Ia menghasilkan input
baru; app memanggil ulang services.pipeline.run_pipeline dengan input itu, lalu companion
menjelaskan perubahannya. Fondasi override sudah ada di TripPreferences.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from core import intent_extract as ie
from core import landmarks
from core import prompt_extract as pe
from core.models import TripPreferences

# ------------------------------------------------------------------ kanonik transport
TRANSPORT_CANON: dict[str, str] = {
    "motor": "Motor", "sepeda motor": "Motor", "ojek": "Motor", "ojol": "Motor",
    "mobil": "Mobil", "rental mobil": "Mobil", "sewa mobil": "Mobil", "mobil pribadi": "Mobil",
    "travel": "Travel", "bus": "Bus", "jalan kaki": "Jalan kaki", "jalan": "Jalan kaki",
}
TRAVEL_STYLE_CANON: dict[str, str] = {
    "santai": "Santai", "pelan": "Santai", "rileks": "Santai", "longgar": "Santai",
    "seimbang": "Seimbang", "normal": "Seimbang", "biasa": "Seimbang",
    "padat": "Padat", "penuh": "Padat", "maksimal": "Padat", "banyak": "Padat",
}


@dataclass
class EffectiveTrip:
    """State trip efektif setelah prompt awal + seluruh perubahan percakapan."""
    query_text: str = ""
    budget_idr: int | None = None
    days: int | None = None
    overnight: bool | None = None
    start_hour: str | None = None
    end_hour: str | None = None
    group_size: int | None = None
    gateway_key: str | None = None
    transport: str | None = None
    travel_style: str = "Seimbang"
    avoid_ferry: bool = False
    dest_kabupaten: str | None = None
    exclude_kabupaten: list[str] = field(default_factory=list)
    avoid_places: list[str] = field(default_factory=list)
    must_visit_ids: list[str] = field(default_factory=list)
    area_ids: list[str] = field(default_factory=list)
    area_kabupaten: list[str] = field(default_factory=list)
    wants_cuisine: bool = False
    # --- baru: preferensi luas ---
    meals_per_day: int = 3
    budget_is_per_person: bool = False
    has_lodging: bool = False
    departure_date: str | None = None
    lodging_type: str | None = None
    cuisine_prefs: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    crowd: str | None = None
    want_hidden_gem: bool | None = None
    best_only: bool = False


@dataclass
class TripSession:
    """Satu sesi percakapan: state efektif + riwayat + snapshot utk undo."""
    trip: EffectiveTrip
    history: list[str] = field(default_factory=list)
    snapshots: list = field(default_factory=list)   # tumpukan salinan trip sebelum berubah


def start_session(text: str, entity_core=None) -> TripSession:
    """Bangun sesi dari prompt awal (memakai parser lengkap intent_extract)."""
    p = ie.parse_intent(text, entity_core)
    transport = (p.transport_suggestion or {}).get("recommended")
    trip = EffectiveTrip(
        query_text=text,
        budget_idr=p.budget_idr, days=p.days, overnight=p.overnight,
        start_hour=p.start_hour, end_hour=p.end_hour, group_size=p.group_size,
        gateway_key=p.gateway_key, transport=transport, travel_style="Seimbang",
        avoid_ferry=False, dest_kabupaten=p.dest_kabupaten,
        exclude_kabupaten=list(p.exclude_kabupaten), avoid_places=list(p.avoid_places),
        must_visit_ids=list(p.must_visit_ids), area_ids=list(p.area_ids),
        area_kabupaten=list(p.area_kabupaten), wants_cuisine=p.wants_cuisine,
        meals_per_day=(p.meals_per_day or 3),
        cuisine_prefs=list(p.cuisine_prefs), themes=list(p.themes), crowd=p.crowd,
        want_hidden_gem=p.want_hidden_gem, best_only=p.best_only,
    )
    return TripSession(trip=trip, history=[], snapshots=[])


# ------------------------------------------------------------------ deteksi tiap delta
def _find_transport(t: str) -> str | None:
    for kw in sorted(TRANSPORT_CANON, key=len, reverse=True):
        if kw in t:
            return TRANSPORT_CANON[kw]
    return None


def _find_style(t: str) -> str | None:
    # hanya jika ada isyarat gaya, hindari salah tangkap 'banyak tempat'
    if any(w in t for w in ("gaya", "tempo", "santai", "padat", "seimbang", "rileks",
                            "pelan", "penuh", "maksimal")):
        for kw in sorted(TRAVEL_STYLE_CANON, key=len, reverse=True):
            if kw in t:
                return TRAVEL_STYLE_CANON[kw]
    return None


def _state_dict(trip: EffectiveTrip) -> dict:
    """Ringkasan STATE trip utk konteks LLM (perubahan relatif)."""
    return {
        "transport": trip.transport, "days": trip.days, "overnight": trip.overnight,
        "budget_idr": trip.budget_idr, "gateway_key": trip.gateway_key,
        "travel_style": trip.travel_style, "avoid_ferry": trip.avoid_ferry,
        "group_size": trip.group_size, "start_hour": trip.start_hour,
        "end_hour": trip.end_hour, "exclude_kabupaten": list(trip.exclude_kabupaten),
        "meals_per_day": trip.meals_per_day, "budget_is_per_person": trip.budget_is_per_person,
        "has_lodging": trip.has_lodging, "departure_date": trip.departure_date,
        "themes": list(trip.themes), "cuisine_prefs": list(trip.cuisine_prefs),
        "crowd": trip.crowd, "lodging_type": trip.lodging_type,
        "want_hidden_gem": trip.want_hidden_gem, "best_only": trip.best_only,
    }


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _apply_delta(trip: EffectiveTrip, delta: dict, entity_core=None) -> list[str]:
    """Terapkan delta preferensi (dict, biasanya dari LLM) ke state. Kembalikan perubahan."""
    ch: list[str] = []

    tr = delta.get("transport")
    if tr in TRANSPORT_CANON.values() and tr != trip.transport:
        ch.append(f"Transport diubah: {trip.transport or 'otomatis'} -> {tr}.")
        trip.transport = tr

    af = delta.get("avoid_ferry")
    if af is True and not trip.avoid_ferry:
        trip.avoid_ferry = True; ch.append("Menghindari penyeberangan ferry bila memungkinkan.")
    elif af is False and trip.avoid_ferry:
        trip.avoid_ferry = False; ch.append("Ferry diperbolehkan lagi.")

    b = _as_int(delta.get("budget_idr"))
    if b and b != trip.budget_idr:
        old = f"Rp{trip.budget_idr:,}" if trip.budget_idr else "belum diisi"
        trip.budget_idr = b; ch.append(f"Budget diubah: {old} -> Rp{b:,}.")

    d = _as_int(delta.get("days"))
    if d and d != trip.days:
        trip.days = d; ch.append(f"Durasi diubah ke {d} hari.")

    ov = delta.get("overnight")
    if isinstance(ov, bool) and ov != trip.overnight:
        trip.overnight = ov
        ch.append("Diubah menjadi menginap." if ov else "Diubah menjadi tanpa menginap.")

    for key, label in (("start_hour", "Jam mulai"), ("end_hour", "Jam selesai")):
        val = delta.get(key)
        if isinstance(val, str) and ":" in val and getattr(trip, key) != val:
            setattr(trip, key, val); ch.append(f"{label} diubah ke {val}.")

    g = _as_int(delta.get("group_size"))
    if g and g != trip.group_size:
        trip.group_size = g; ch.append(f"Jumlah orang diubah ke {g}.")

    gw = delta.get("gateway_key")
    if gw in ("parapat", "balige", "pangururan", "tarutung") and gw != trip.gateway_key:
        trip.gateway_key = gw; ch.append(f"Gerbang masuk diubah ke {gw.title()}.")

    stl = delta.get("travel_style")
    if stl in TRAVEL_STYLE_CANON.values() and stl != trip.travel_style:
        trip.travel_style = stl; ch.append(f"Gaya perjalanan diubah ke {stl}.")

    for kab in (delta.get("exclude_kabupaten") or []):
        if kab in ("Dairi", "Humbang Hasundutan", "Samosir", "Simalungun",
                   "Tapanuli Utara", "Toba") and kab not in trip.exclude_kabupaten:
            trip.exclude_kabupaten.append(kab)
            if trip.dest_kabupaten == kab:
                trip.dest_kabupaten = None
            ch.append(f"Kabupaten {kab} dikecualikan.")
    for kab in (delta.get("allow_kabupaten") or []):
        if kab in trip.exclude_kabupaten:
            trip.exclude_kabupaten.remove(kab); ch.append(f"Kabupaten {kab} diperbolehkan lagi.")

    for pl in (delta.get("avoid_places") or []):
        p = str(pl).strip().lower()
        if p and p not in trip.avoid_places:
            trip.avoid_places.append(p); ch.append(f"Area '{p}' dihindari.")

    add = [str(x) for x in (delta.get("add_places") or []) if str(x).strip()]
    if add and entity_core is not None:
        res = landmarks.resolve_places(add, entity_core)
        for eid in res["must_visit_ids"]:
            if eid not in trip.must_visit_ids:
                trip.must_visit_ids.append(eid); ch.append(f"Ditambahkan ke wajib-kunjung: {eid}.")
        for eid in res["area_ids"]:
            if eid not in trip.area_ids:
                trip.area_ids.append(eid)
        if res["area_ids"]:
            ch.append(f"Preferensi kawasan ditambah ({len(res['area_ids'])} tempat).")
        if res["unmatched"]:
            ch.append(f"Tak ditemukan: {res['unmatched']}.")

    rem = [str(x) for x in (delta.get("remove_places") or []) if str(x).strip()]
    if rem and entity_core is not None:
        res = landmarks.resolve_places(rem, entity_core)
        for eid in res["must_visit_ids"] + res["area_ids"]:
            if eid in trip.must_visit_ids:
                trip.must_visit_ids.remove(eid); ch.append(f"Dihapus dari wajib-kunjung: {eid}.")
            if eid in trip.area_ids:
                trip.area_ids.remove(eid)

    # --- field baru -------------------------------------------------------------
    mp = _as_int(delta.get("meals_per_day"))
    if mp and 1 <= mp <= 6 and mp != trip.meals_per_day:
        trip.meals_per_day = mp; ch.append(f"Jumlah makan diubah ke {mp} kali/hari.")

    bpp = delta.get("budget_is_per_person")
    if isinstance(bpp, bool) and bpp != trip.budget_is_per_person:
        trip.budget_is_per_person = bpp
        ch.append("Budget dihitung per orang." if bpp else "Budget dihitung total rombongan.")

    hl = delta.get("has_lodging")
    if isinstance(hl, bool) and hl != trip.has_lodging:
        trip.has_lodging = hl
        ch.append("Anda sudah punya penginapan (tak dicarikan)." if hl
                  else "Penginapan akan dicarikan.")

    dd = delta.get("departure_date")
    if isinstance(dd, str) and len(dd) >= 8 and dd != trip.departure_date:
        trip.departure_date = dd; ch.append(f"Tanggal berangkat diatur ke {dd}.")

    lt = delta.get("lodging_type")
    if isinstance(lt, str) and lt and lt != trip.lodging_type:
        trip.lodging_type = lt; ch.append(f"Preferensi penginapan: {lt}.")

    for cp in (delta.get("cuisine_prefs") or []):
        c = str(cp).strip().lower()
        if c and c not in trip.cuisine_prefs:
            trip.cuisine_prefs.append(c); ch.append(f"Preferensi kuliner ditambah: {c}.")

    for th in (delta.get("themes") or []):
        th = str(th).strip().lower()
        if th and th not in trip.themes:
            trip.themes.append(th); ch.append(f"Tema wisata ditambah: {th}.")

    cr = delta.get("crowd")
    if cr in ("ramai", "sepi") and cr != trip.crowd:
        trip.crowd = cr; ch.append(f"Suasana diprioritaskan: {cr}.")

    bo = delta.get("best_only")
    if isinstance(bo, bool) and bo != trip.best_only:
        trip.best_only = bo
        if bo:
            trip.want_hidden_gem = False
        ch.append("Fokus ke tempat terbaik/teratas (tanpa hidden gem)." if bo
                  else "Boleh menyertakan hidden gem lagi.")

    wh = delta.get("want_hidden_gem")
    if isinstance(wh, bool) and wh != trip.want_hidden_gem and not trip.best_only:
        trip.want_hidden_gem = wh
        ch.append("Akan diselipkan satu hidden gem." if wh else "Hidden gem dinonaktifkan.")

    return ch


def apply_message(session: TripSession, text: str, entity_core=None) -> tuple[TripSession, list[str]]:
    """Terapkan satu pesan lanjutan. Kembalikan (session, daftar_perubahan).

    Mendukung beberapa perubahan sekaligus dalam satu pesan. Bila tak ada perubahan
    terdeteksi, kembalikan daftar kosong (app bisa jawab 'belum ada yang diubah').
    """
    t = text.lower().strip()
    trip = session.trip
    changes: list[str] = []

    # ---- COBA LLM DULU (tahan variasi kalimat & typo) ----------------------------
    try:
        from services import llm_delta
        if llm_delta.llm_available():
            delta = llm_delta.parse_delta(text, _state_dict(trip))
            if delta:
                llm_changes = _apply_delta(trip, delta, entity_core)
                if llm_changes:
                    session.history.extend(llm_changes)
                    return session, llm_changes
                # LLM tak menemukan perubahan -> lanjut cek regex sbg jaring pengaman
    except Exception:
        pass  # LLM opsional; apa pun gagal -> regex di bawah

    # ---- FALLBACK REGEX (deterministik, tanpa LLM) -------------------------------
    _FERRY = r"(?:ferry|ferri|fery|feri|feery|kapal|nyebrang|nyeberang|menyeberang|penyeberangan)"
    _NObefore = r"(?:hindari|jangan|tanpa|no|ogah|males|malas|enggan)"
    _NOmau = r"(?:tidak|tak|gak|ga|nggak|ngga|enggak)\s+mau(?:\s+naik)?"
    if re.search(rf"(?:{_NObefore}|{_NOmau})\s+(?:naik\s+)?{_FERRY}", t) or \
       re.search(rf"{_FERRY}.{{0,8}}(?:{_NObefore})", t):
        if not trip.avoid_ferry:
            trip.avoid_ferry = True
            changes.append("Menghindari penyeberangan ferry bila memungkinkan.")
    elif re.search(rf"(?:boleh|pakai|mau|naik)\s+(?:naik\s+)?{_FERRY}", t) and \
            not re.search(rf"(?:{_NObefore}|{_NOmau})", t):
        if trip.avoid_ferry:
            trip.avoid_ferry = False
            changes.append("Ferry diperbolehkan lagi.")

    # ---- TRANSPORT: moda ----------------------------------------------------------
    if re.search(r"(transport|kendaraan|naik|pakai|ganti|gunakan|ubah)", t):
        mode = _find_transport(t)
        if mode and mode != trip.transport:
            old = trip.transport or "otomatis"
            trip.transport = mode
            changes.append(f"Transport diubah: {old} -> {mode}.")

    # ---- BUDGET -------------------------------------------------------------------
    if re.search(r"budget|anggaran|dana", t) or re.search(r"(jadi|naik|turun).{0,6}rp", t):
        new_budget = pe.extract_budget(t)
        if new_budget and new_budget != trip.budget_idr:
            old = f"Rp{trip.budget_idr:,}" if trip.budget_idr else "belum diisi"
            trip.budget_idr = new_budget
            changes.append(f"Budget diubah: {old} -> Rp{new_budget:,}.")

    # ---- DURASI / MALAM -----------------------------------------------------------
    # tambah/kurang malam
    if re.search(r"tambah.{0,10}(malam|nginap|menginap)", t):
        trip.days = (trip.days or 1) + 1
        trip.overnight = True
        changes.append(f"Tambah 1 malam -> jadi {trip.days} hari, menginap.")
    elif re.search(r"tambah.{0,10}hari", t):
        trip.days = (trip.days or 1) + 1
        if trip.days > 1:
            trip.overnight = True
        changes.append(f"Tambah 1 hari -> jadi {trip.days} hari.")
    else:
        # set eksplisit "jadi N hari (M malam)"
        m_days, m_over, reason = ie.infer_days_overnight(t, has_time_window=False)
        if m_days is not None and (m_days != trip.days or (m_over is not None and m_over != trip.overnight)):
            trip.days = m_days
            trip.overnight = m_over
            label = f"{m_days} hari" + ("" if m_over else ", tanpa menginap")
            changes.append(f"Durasi diubah: {label}.")

    # menginap on/off eksplisit
    if re.search(r"(tidak|tanpa|jangan).{0,6}(nginap|menginap|bermalam)", t):
        if trip.overnight is not False:
            trip.overnight = False
            changes.append("Diubah menjadi tanpa menginap.")
    elif re.search(r"(mau|pakai|dengan).{0,6}(nginap|menginap|penginapan)", t):
        if trip.overnight is not True:
            trip.overnight = True
            changes.append("Diubah menjadi menginap.")

    # ---- JENDELA JAM --------------------------------------------------------------
    sh, eh = ie.extract_time_window(t)
    if sh and sh != trip.start_hour:
        trip.start_hour = sh
        changes.append(f"Jam mulai diubah ke {sh}.")
    if eh and eh != trip.end_hour:
        trip.end_hour = eh
        changes.append(f"Jam selesai diubah ke {eh}.")

    # ---- GROUP --------------------------------------------------------------------
    if re.search(r"orang|berdua|bertiga|berempat|berlima|sendiri|rombongan|kami|kita", t):
        g = pe.extract_group_size(t)
        if g and g != trip.group_size:
            trip.group_size = g
            changes.append(f"Jumlah orang diubah ke {g}.")

    # ---- MAKAN & KUALITATIF (regex) ----------------------------------------------
    if "makan" in t or "kali sehari" in t or "kuliner" in t:
        mp = ie.extract_meals_per_day(t)
        if mp and mp != trip.meals_per_day:
            trip.meals_per_day = mp
            changes.append(f"Jumlah makan diubah ke {mp} kali/hari.")
    if "per orang" in t or "per pax" in t or "masing-masing" in t or "tiap orang" in t:
        if not trip.budget_is_per_person:
            trip.budget_is_per_person = True
            changes.append("Budget dihitung per orang.")
    for th in ie.extract_themes(t):
        if th not in trip.themes:
            trip.themes.append(th); changes.append(f"Tema wisata ditambah: {th}.")
    for cp in ie.extract_cuisine_prefs(t):
        if cp not in trip.cuisine_prefs:
            trip.cuisine_prefs.append(cp); changes.append(f"Preferensi kuliner ditambah: {cp}.")
    cr = ie.extract_crowd(t)
    if cr and cr != trip.crowd:
        trip.crowd = cr; changes.append(f"Suasana diprioritaskan: {cr}.")
    if ie.wants_best_only(t) and not trip.best_only:
        trip.best_only = True; trip.want_hidden_gem = False
        changes.append("Fokus ke tempat terbaik/teratas (tanpa hidden gem).")
    elif ie.wants_hidden_gem(t) and trip.want_hidden_gem is not True and not trip.best_only:
        trip.want_hidden_gem = True
        changes.append("Akan diselipkan satu hidden gem.")

    # ---- GATEWAY / ORIGIN ---------------------------------------------------------
    if re.search(r"gerbang|lewat|masuk dari|via", t):
        from core import gateways as gw
        for g in gw.GATEWAYS:
            if g.key in t or g.label.lower() in t:
                if trip.gateway_key != g.key:
                    trip.gateway_key = g.key
                    changes.append(f"Gerbang masuk diubah ke {g.label}.")
                break

    # ---- EXCLUSION on/off ---------------------------------------------------------
    ex_kab, ex_avoid = ie.extract_exclusions(t)
    for k in ex_kab:
        if k not in trip.exclude_kabupaten:
            trip.exclude_kabupaten.append(k)
            if trip.dest_kabupaten == k:
                trip.dest_kabupaten = None
            changes.append(f"Kabupaten {k} dikecualikan.")
    for a in ex_avoid:
        if a not in trip.avoid_places:
            trip.avoid_places.append(a)
            changes.append(f"Area '{a}' dihindari.")
    # batalkan exclusion: "boleh ke X lagi" / "masukkan X kembali"
    m_undo = re.search(r"(?:boleh|masukkan|tambahkan).{0,20}?(dairi|humbang hasundutan|samosir|simalungun|tapanuli utara|toba)\b.*(lagi|kembali)", t)
    if m_undo:
        kk = m_undo.group(1).title().replace("Humbang Hasundutan", "Humbang Hasundutan")
        for k in list(trip.exclude_kabupaten):
            if k.lower() == m_undo.group(1):
                trip.exclude_kabupaten.remove(k)
                changes.append(f"Kabupaten {k} diperbolehkan lagi.")

    # ---- MUST-VISIT tambah / hapus ------------------------------------------------
    m_add = re.search(r"(?:tambahkan|masukkan|mau ke|wajib ke|sekalian ke|ke)\s+([a-z0-9 ]{3,40})", t)
    if re.search(r"tambahkan|masukkan|wajib|sekalian", t) and entity_core is not None:
        phrases = ie.extract_place_phrases(t)
        # bila tak ada pola 'seperti', ambil frasa setelah kata perintah
        if not phrases and m_add:
            phrases = [m_add.group(1).strip()]
        if phrases:
            res = landmarks.resolve_places(phrases, entity_core)
            for eid in res["must_visit_ids"]:
                if eid not in trip.must_visit_ids:
                    trip.must_visit_ids.append(eid)
                    changes.append(f"Ditambahkan ke wajib-kunjung: {eid}.")
            for eid in res["area_ids"]:
                if eid not in trip.area_ids:
                    trip.area_ids.append(eid)
            if res["area_ids"]:
                changes.append(f"Preferensi kawasan ditambah ({len(res['area_ids'])} tempat).")
            if res["unmatched"]:
                changes.append(f"Tak ditemukan: {res['unmatched']}.")

    m_rm = re.search(r"(?:hapus|batalkan|buang|jangan).{0,20}", t)
    if re.search(r"hapus|batalkan|buang", t) and entity_core is not None:
        phrases = ie.extract_place_phrases(t) or ([m_add.group(1).strip()] if m_add else [])
        if phrases:
            res = landmarks.resolve_places(phrases, entity_core)
            for eid in res["must_visit_ids"] + res["area_ids"]:
                if eid in trip.must_visit_ids:
                    trip.must_visit_ids.remove(eid); changes.append(f"Dihapus dari wajib-kunjung: {eid}.")
                if eid in trip.area_ids:
                    trip.area_ids.remove(eid)

    # ---- GAYA PERJALANAN ----------------------------------------------------------
    style = _find_style(t)
    if style and style != trip.travel_style:
        trip.travel_style = style
        changes.append(f"Gaya perjalanan diubah ke {style}.")

    if changes:
        session.history.extend(changes)
    return session, changes


# ------------------------------------------------------------------ ke input pipeline
def to_pipeline_kwargs(session: TripSession) -> dict:
    """Ubah state efektif menjadi argumen run_pipeline + TripPreferences.

    Mengembalikan dict siap dipakai: run_pipeline(**kw['run'], prefs=kw['prefs']).
    """
    trip = session.trip
    prefs = TripPreferences(
        gateway_key=trip.gateway_key,          # None = biar deteksi/dari prompt
        transport_override=trip.transport,
    )
    # field baru (bila models.py sudah diperluas) — set defensif via setattr
    for attr, val in (
        ("overnight_override", trip.overnight),
        ("start_hour_override", trip.start_hour),
        ("end_hour_override", trip.end_hour),
        ("avoid_ferry", trip.avoid_ferry),
        ("must_visit_ids", list(trip.must_visit_ids)),
        ("exclude_kabupaten", list(trip.exclude_kabupaten)),
        ("avoid_places", list(trip.avoid_places)),
        ("group_size", trip.group_size),
        ("meals_per_day", trip.meals_per_day),
        ("has_lodging", trip.has_lodging),
        ("departure_date", trip.departure_date),
        ("budget_is_per_person", trip.budget_is_per_person),
        ("themes", list(trip.themes)),
        ("cuisine_prefs", list(trip.cuisine_prefs)),
        ("crowd", trip.crowd),
        ("lodging_type", trip.lodging_type),
        ("want_hidden_gem", trip.want_hidden_gem),
        ("best_only", trip.best_only),
    ):
        if hasattr(prefs, attr):
            setattr(prefs, attr, val)

    return {
        "run": {
            "query_text": trip.query_text,
            "budget_idr": trip.budget_idr,
            "days": trip.days,
            "transport": trip.transport or "Mobil",
            "travel_style": trip.travel_style,
            "k": None,   # dihitung pipeline dari days x gaya
        },
        "prefs": prefs,
    }


def summarize(session: TripSession) -> str:
    """Ringkasan state efektif (untuk ditampilkan/dijelaskan ke user)."""
    tr = session.trip
    parts = [
        f"Budget: {('Rp%s' % format(tr.budget_idr, ',')) if tr.budget_idr else 'belum diisi'}",
        f"Durasi: {tr.days or '?'} hari" + (" (menginap)" if tr.overnight else " (tanpa menginap)" if tr.overnight is False else ""),
        f"Gerbang: {tr.gateway_key or 'default'}",
        f"Transport: {tr.transport or 'otomatis'}" + (", hindari ferry" if tr.avoid_ferry else ""),
        f"Gaya: {tr.travel_style}",
    ]
    if tr.start_hour or tr.end_hour:
        parts.append(f"Jam: {tr.start_hour or '08:00'}-{tr.end_hour or '18:00'}")
    if tr.dest_kabupaten:
        parts.append(f"Fokus: {tr.dest_kabupaten}")
    if tr.exclude_kabupaten:
        parts.append(f"Kecuali: {', '.join(tr.exclude_kabupaten)}")
    if tr.avoid_places:
        parts.append(f"Hindari: {', '.join(tr.avoid_places)}")
    if tr.must_visit_ids:
        parts.append(f"Wajib: {', '.join(tr.must_visit_ids)}")
    return " | ".join(parts)


def detect_stop_swap(text: str) -> dict | None:
    """Deteksi permintaan mengganti SATU stop dgn alternatif.

    Menangani: 'ubah jadwal jam 15.31 jadi bukit terdekat', 'ganti Air Terjun A ke
    tempat lain', 'yang jam 3 sore ganti jadi pantai terdekat'.

    Kembalikan {by: 'time'|'name', ref: str, target_type: str|None} atau None.
    - by='time': ref = 'HH:MM' atau 'HH' (jam yang disebut)
    - by='name': ref = potongan nama tempat yang disebut
    - target_type: jenis pengganti yg diminta (bukit/pantai/air terjun/dst) bila ada
    """
    import re as _re
    t = text.lower()
    # harus ada kata kunci ganti/ubah
    if not _re.search(r"(ubah|ganti|tukar|ilang|hapus|hilangkan|ubahlah|gantilah|jadikan)", t):
        return None

    # target type (pengganti yang diminta)
    target_type = None
    for kw, canon in [("bukit", "bukit"), ("pantai", "pantai"), ("air terjun", "air terjun"),
                      ("danau", "danau"), ("museum", "museum"), ("desa", "desa wisata"),
                      ("pemandian", "pemandian"), ("gereja", "gereja"), ("kuliner", "restaurant"),
                      ("makan", "restaurant"), ("resto", "restaurant"), ("cafe", "restaurant")]:
        if kw in t:
            target_type = canon
            break

    # referensi berdasar JAM (mis. "jam 15.31", "jam 3 sore", "pukul 15:31")
    m_time = _re.search(r"(?:jam|pukul)\s*(\d{1,2})[.:]?(\d{2})?", t)
    if m_time:
        hh = m_time.group(1)
        mm = m_time.group(2) or "00"
        return {"by": "time", "ref": f"{int(hh):02d}:{mm}", "target_type": target_type}

    # referensi berdasar NAMA tempat (mis. "ganti Air Terjun Situmurun")
    m_name = _re.search(r"(?:ubah|ganti|tukar|hapus|hilangkan)\s+(?:jadwal\s+)?"
                        r"(?:yang\s+ke\s+|ke\s+|tempat\s+)?([a-z][a-z\s]{3,40}?)"
                        r"(?:\s+(?:jadi|ke|menjadi|dengan)|$)", t)
    if m_name:
        ref = m_name.group(1).strip()
        # buang kata umum di ujung
        ref = _re.sub(r"\b(jadi|ke|menjadi|dengan|yang|tempat|jadwal)\b", "", ref).strip()
        if len(ref) >= 4:
            return {"by": "name", "ref": ref, "target_type": target_type}
    return None


def resolve_stop_swap(swap: dict, itin, reco, matrix, entity_core) -> dict | None:
    """Terjemahkan permintaan swap -> (buang entity_id lama, tambah entity_id baru).

    itin: itinerary aktif (DataFrame). reco: rekomendasi (kandidat pengganti).
    matrix: travel_matrix (cari terdekat). entity_core: utk nama & tipe.
    Kembalikan {remove_id, add_id, remove_name, add_name, reason} atau None bila tak ketemu.
    """
    import pandas as _pd
    if itin is None or len(itin) == 0:
        return None

    # 1) temukan stop yang dimaksud
    target = None
    if swap["by"] == "time":
        # cocokkan jam (arrive_time) terdekat dgn ref
        ref = swap["ref"]
        if "arrive_time" in itin.columns:
            cand = itin[itin["entity_type"] != "lodging"].copy()
            # cocok persis dulu
            exact = cand[cand["arrive_time"].astype(str).str.startswith(ref[:2])]
            target = (exact.iloc[0] if len(exact) else None)
            if target is None and len(cand):
                target = cand.iloc[0]
    else:  # by name
        ref = swap["ref"].lower()
        cand = itin[itin["display_name"].astype(str).str.lower().str.contains(ref, na=False)]
        target = cand.iloc[0] if len(cand) else None

    if target is None:
        return None
    remove_id = target["entity_id"]
    remove_name = target.get("display_name", remove_id)
    origin_loc = remove_id  # cari pengganti terdekat DARI lokasi stop lama

    # 2) cari kandidat pengganti: dari reco dulu; bila kosong, dari SEMUA entity.
    in_itin = set(itin["entity_id"])
    cands = reco[~reco["entity_id"].isin(in_itin)].copy() if reco is not None else None
    tt = swap.get("target_type")

    def _filter_type(df):
        if df is None or len(df) == 0:
            return df
        if tt == "restaurant":
            return df[df["entity_type"] == "restaurant"]
        if tt:
            return df[df["display_name"].astype(str).str.lower().str.contains(tt, na=False)]
        return df[df["entity_type"] == "attraction"]

    cands = _filter_type(cands)
    # fallback: reco tak punya tipe yg diminta -> cari dari seluruh entity_core
    if (cands is None or len(cands) == 0) and entity_core is not None:
        allc = entity_core[~entity_core["entity_id"].isin(in_itin)].copy()
        cands = _filter_type(allc)
    if cands is None or len(cands) == 0:
        return None

    # 3) urutkan kandidat berdasar jarak dari stop lama (terdekat menang)
    if matrix is not None and len(matrix):
        d = matrix[(matrix["from_entity_id"] == origin_loc)
                   & (matrix["mode"] != "unreachable")]
        dist = d.set_index("to_entity_id")["network_km"].to_dict()
        cands = cands.assign(_d=cands["entity_id"].map(dist).fillna(9999)).sort_values("_d")
    add_row = cands.iloc[0]
    add_id = add_row["entity_id"]
    add_name = add_row.get("display_name", add_id)
    dist_km = add_row.get("_d", None)
    reason = (f"terdekat dari {remove_name}" +
              (f" (~{dist_km:.0f} km)" if dist_km is not None and dist_km < 9999 else ""))
    return {"remove_id": remove_id, "add_id": add_id,
            "remove_name": remove_name, "add_name": add_name, "reason": reason}
