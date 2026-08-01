"""services/pipeline.py — orkestrasi nb10 -> nb11 -> nb12.

Satu fungsi publik: run_pipeline(). Ia mencoba memanggil logika NYATA (bila artifact &
notebook wrapper tersedia); bila tidak, jatuh ke dummy yang berbentuk identik. Setiap
tahap melaporkan mode-nya (real/dummy) sehingga UI bisa jujur menandainya.

Sprint 1: hanya menjalankan pipeline & mengumpulkan hasil. Tanpa weather/opportunity/replanning.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from core import config, costing, dummy, gateways, loaders, lodging
from core.models import ItineraryQuery, RecommendationQuery, TripPreferences


@dataclass
class StageStatus:
    """Status satu tahap pipeline."""
    name: str
    mode: str            # "real" | "dummy" | "error"
    detail: str = ""
    seconds: float = 0.0


@dataclass
class TripResult:
    """Hasil lengkap satu kali Generate Trip."""
    intent: RecommendationQuery | None = None
    recommendations: pd.DataFrame | None = None
    itinerary: pd.DataFrame | None = None
    itinerary_meta: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, Any] = field(default_factory=dict)
    base_camp: dict[str, Any] | None = None
    n_far_dropped: int = 0
    budget_fit_mode: bool = False
    budget_plan: Any = None
    gateway: Any = None
    companion: Any = None
    weather_error: str | None = None
    stages: list[StageStatus] = field(default_factory=list)
    query_text: str = ""
    detected_city: dict | None = None
    transport_suggestion: dict | None = None
    destination_kabupaten: str | None = None
    group_size: int | None = None
    parsed: Any = None
    exclude_kabupaten: list = field(default_factory=list)
    must_visit_ids: list = field(default_factory=list)
    transport: Any = None    # ringkasan ongkos transport (core.transport_cost.summarize)

    @property
    def any_dummy(self) -> bool:
        return any(s.mode != "real" for s in self.stages)


# ----------------------------------------------------------------------------- helpers
def _try_real_intent(text: str) -> tuple[RecommendationQuery | None, str]:
    """Coba nb10 nyata (butuh LLM). Kembalikan (query|None, detail)."""
    if not config.LLM_API_KEY:
        return None, "LLM_API_KEY kosong"
    try:
        from core import nb10_wrapper
        q = nb10_wrapper.understand(text)
        return q, "LLM parse OK"
    except Exception as e:  # noqa: BLE001 — degradasi anggun ke dummy
        return None, f"nb10 gagal: {e}"


def _try_real_reco(query: RecommendationQuery, art: dict) -> tuple[pd.DataFrame | None, str]:
    """Coba nb11 nyata (butuh artifact)."""
    try:
        from core import nb11_wrapper
        df = nb11_wrapper.recommend(query, art)
        return df, f"{len(df)} rekomendasi"
    except Exception as e:  # noqa: BLE001
        return None, f"nb11 gagal: {e}"


def _try_real_itin(topk: pd.DataFrame, iq: ItineraryQuery, art: dict) -> tuple[pd.DataFrame | None, dict, str]:
    """Coba nb12 nyata (butuh artifact)."""
    try:
        from core import nb12_wrapper
        itin, meta = nb12_wrapper.build(topk, iq, art)
        return itin, meta, f"{len(itin)} stop / {itin['day'].nunique() if len(itin) else 0} hari"
    except Exception as e:  # noqa: BLE001
        return None, {}, f"nb12 gagal: {e}"


def _enforce_meals(itin: pd.DataFrame, cap: int, must_visit_ids: list) -> pd.DataFrame:
    """Rapikan makan SETELAH nb12: buang duplikat, batasi restoran/hari, tak beruntun.

    - hapus entity ganda (mis. restoran sama muncul 2x).
    - per hari maksimal `cap` restoran; jangan dua restoran berturut-turut.
    - wisata (attraction) tak pernah dibuang; restoran wajib (must_visit) diprioritaskan.
    """
    if itin is None or len(itin) == 0 or "entity_type" not in itin.columns:
        return itin
    must = set(must_visit_ids or [])
    seen: set = set()
    keep_idx: list = []
    for day in sorted(itin["day"].unique()):
        grp = itin[itin["day"] == day].sort_values("order")
        n_rest = 0
        last_was_rest = False
        for idx, r in grp.iterrows():
            eid = r["entity_id"]
            if eid in seen:                      # duplikat -> buang
                continue
            if r["entity_type"] == "restaurant":
                is_must = eid in must
                if (n_rest >= cap or last_was_rest) and not is_must:
                    continue                     # buang restoran berlebih / beruntun
                n_rest += 1
                last_was_rest = True
            else:
                last_was_rest = False
            seen.add(eid)
            keep_idx.append(idx)
    out = itin.loc[keep_idx].copy()
    out["order"] = out.groupby("day").cumcount() + 1   # re-number rapi
    return out.reset_index(drop=True)


# ----------------------------------------------------------------------------- public
def run_pipeline(query_text: str, budget_idr: int | None, days: int,
                 transport: str, travel_style: str, k: int,
                 prefs: TripPreferences | None = None) -> TripResult:
    """Jalankan nb10->11->12 + gerbang, base camp, budget adaptif, lodging-keluar-Top-K.

    prefs: preferensi opsional (progressive disclosure). Bila None, pakai default —
    user tetap dapat hasil tanpa mengisi apa pun.
    """
    prefs = prefs or TripPreferences()
    result = TripResult(query_text=query_text)
    art = loaders.load_all()
    profile_df = art["profile"] if art is not None else None
    matrix_df = art["matrix"] if art is not None else None

    # ---- PARSE PROMPT (parser lengkap: budget, durasi, jendela jam, origin landmark/kota,
    #      exclusion 'selain X', must-visit). Nilai sidebar tetap menang bila diisi. ------
    from core import intent_extract as _ie
    entity_core_df = (art["entity_core"] if (art is not None and "entity_core" in art
                                             and len(art["entity_core"])) else None)
    parsed = _ie.parse_intent(query_text, entity_core_df)
    result.parsed = parsed

    if budget_idr is None and parsed.budget_idr is not None:
        budget_idr = parsed.budget_idr
    if days is None and parsed.days is not None:
        days = parsed.days
    if days is None:
        days = 2
    result.group_size = parsed.group_size if parsed.group_size is not None else prefs.group_size

    # mode HEMAT: user minta "sesuaikan dengan budget" -> prioritaskan murah, jaga tak lewat
    budget_fit = _ie.wants_budget_fit(query_text)
    result.budget_fit_mode = budget_fit

    # overnight efektif: override prefs > parser > (menginap bila >1 hari)
    if prefs.overnight_override is not None:
        overnight_eff = prefs.overnight_override
    elif parsed.overnight is not None:
        overnight_eff = parsed.overnight
    else:
        overnight_eff = days > 1
    # jendela jam efektif: override prefs > parser > default nb12
    start_hour_eff = prefs.start_hour_override or parsed.start_hour or "08:00"
    end_hour_eff = prefs.end_hour_override or parsed.end_hour or "18:00"
    # hindari ferry: override prefs > (transport 'Jalan kaki' = hindari)
    avoid_ferry_eff = bool(prefs.avoid_ferry) or (transport == "Jalan kaki")

    if not travel_style:
        travel_style = "Seimbang"
    k = config.compute_topk(days, travel_style)

    # ---- Gerbang: manual sidebar > landmark/kota dari prompt > default -----------
    gateway_key = prefs.gateway_key
    user_picked_gateway = prefs.gateway_key not in (None, "")
    detected_city = None
    transport_suggestion = None
    if not user_picked_gateway:
        if parsed.gateway_key:
            gateway_key = parsed.gateway_key
            detected_city = {"city": parsed.origin_name, "gateway_key": parsed.gateway_key,
                             "distance_km": parsed.origin_distance_km, "kind": parsed.origin_kind}
            transport_suggestion = parsed.transport_suggestion
        if gateway_key is None:
            gateway_key = config.DEFAULT_GATEWAY_KEY
    result.detected_city = detected_city
    result.transport_suggestion = transport_suggestion

    # tujuan (soft) + exclusion + must-visit dari parser & preferensi percakapan
    dest_kab = parsed.dest_kabupaten
    result.destination_kabupaten = dest_kab
    exclude_kab = list(dict.fromkeys(list(parsed.exclude_kabupaten) + list(prefs.exclude_kabupaten)))
    avoid_places = list(dict.fromkeys(
        [a.lower() for a in (list(parsed.avoid_places) + list(prefs.avoid_places))]))
    must_visit_ids = list(dict.fromkeys(list(parsed.must_visit_ids) + list(prefs.must_visit_ids)))
    result.exclude_kabupaten = exclude_kab
    result.must_visit_ids = must_visit_ids

    gateway = gateways.get_gateway(gateway_key)
    result.gateway = gateway
    anchor_id = gateways.resolve_anchor(gateway, profile_df, matrix_df)

    # ---- Tahap 1: Intent (nb10) --------------------------------------------------
    t0 = time.perf_counter()
    q, detail = _try_real_intent(query_text)
    mode = "real" if q is not None else "dummy"
    if q is None:
        q = dummy.dummy_intent(query_text)
    if budget_idr is not None:
        q.budget_idr = int(budget_idr)
    q.k = int(k)
    # tujuan spesifik: PREFERENSI LEMBUT (bukan filter keras). Filter keras exclude_kabupaten
    # mempersempit kandidat & memicu bug NA di nb12. Sebagai gantinya, minta lebih banyak
    # kandidat lalu prioritaskan kabupaten tujuan di lapisan dashboard (setelah nb11).
    if dest_kab is not None:
        q.k = max(int(k), 40)   # ambil lebih banyak agar cukup dari kabupaten tujuan
    # gerbang menimpa origin: titik awal = jangkar gerbang pilihan user
    if anchor_id is not None:
        q.origin_id = anchor_id
        q.origin_city = None
    result.intent = q
    result.stages.append(StageStatus("Intent (nb10)", mode, detail, time.perf_counter() - t0))

    # ---- Tahap 2: Recommendation (nb11) -----------------------------------------
    t0 = time.perf_counter()
    if art is not None:
        reco, detail = _try_real_reco(q, art)
        mode = "real" if reco is not None else "dummy"
    else:
        reco, detail, mode = None, "artifact tak tersedia", "dummy"
    if reco is None:
        reco = dummy.dummy_recommendations(k=q.k, max_distance_km=q.max_distance_km)
    # LODGING KELUAR TOP-K: penginapan bukan destinasi wisata
    reco = lodging.strip_lodging_from_topk(reco)
    # PREFERENSI TUJUAN (lembut): bila user sebut kabupaten, urutkan yg di kabupaten itu ke atas.
    # Tak membuang yang lain (agar nb12 tetap dapat kandidat cukup & tak kena bug NA).
    if dest_kab is not None and "kabupaten" in reco.columns and len(reco):
        in_dest = reco["kabupaten"].astype("object") == dest_kab
        reco = pd.concat([reco[in_dest], reco[~in_dest]]).reset_index(drop=True)
        # batasi ke Top-K asli setelah diprioritaskan (yg tujuan naik ke atas)
        orig_k = config.compute_topk(days, travel_style)
        if len(reco) > orig_k:
            reco = reco.head(orig_k)

    # EXCLUSION (dashboard-layer, bukan hard-filter nb11 -> hindari bug NA nb12):
    # buang kabupaten yang dikecualikan & area yang dihindari, TAPI jangan sampai kosong.
    if exclude_kab and "kabupaten" in reco.columns and len(reco):
        keep = ~reco["kabupaten"].astype("object").isin(exclude_kab)
        if keep.sum() >= 3:                       # sisakan cukup kandidat utk nb12
            reco = reco[keep].reset_index(drop=True)
    if avoid_places and "display_name" in reco.columns and len(reco):
        def _hit(row) -> bool:
            blob = f"{row.get('display_name','')} {row.get('kabupaten','')}".lower()
            return any(a in blob for a in avoid_places)
        keep = ~reco.apply(_hit, axis=1)
        if keep.sum() >= 3:
            reco = reco[keep].reset_index(drop=True)

    # INJEKSI MUST-VISIT: pastikan tempat wajib ada di Top-K agar nb12 bisa menempatkannya.
    if must_visit_ids and profile_df is not None and len(reco):
        have = set(reco["entity_id"])
        add_ids = [mid for mid in must_visit_ids if mid not in have]
        if add_ids:
            add_rows = profile_df[profile_df["entity_id"].isin(add_ids)].copy()
            if len(add_rows):
                if "display_name" not in add_rows.columns and entity_core_df is not None:
                    add_rows = add_rows.merge(
                        entity_core_df[["entity_id", "display_name"]], on="entity_id", how="left")
                new_rows = []
                for _, r in add_rows.iterrows():
                    row = {c: (r[c] if c in add_rows.columns else None) for c in reco.columns}
                    row["entity_id"] = r["entity_id"]
                    row["display_name"] = r.get("display_name", r["entity_id"])
                    row["entity_type"] = r.get("entity_type", "attraction")
                    row["kabupaten"] = r.get("kabupaten", None)
                    if "final_score" in reco.columns:
                        row["final_score"] = 1.0    # prioritas tinggi (wajib)
                    if "requires_ferry" in reco.columns:
                        row["requires_ferry"] = False
                    new_rows.append(row)
                reco = pd.concat([pd.DataFrame(new_rows), reco], ignore_index=True)

    # BATAS MAKAN CERDAS: batasi jumlah restoran agar tak "habis makan, makan lagi".
    # Default 2/hari; naik bila user fokus kuliner atau minta lebih; wisata TAK dikurangi.
    if parsed.meals_per_day:
        meals_target = parsed.meals_per_day
    elif getattr(parsed, "culinary_focus", False) or getattr(prefs, "cuisine_prefs", None):
        meals_target = 3
    else:
        meals_target = 2
    max_meals = max(1, meals_target) * max(1, days)
    if "entity_type" in reco.columns and len(reco):
        is_rest = reco["entity_type"] == "restaurant"
        n_rest = int(is_rest.sum())
        if n_rest > max_meals:
            rest = reco[is_rest]
            rest_sorted = (rest.sort_values("final_score", ascending=False)
                           if "final_score" in rest.columns else rest)
            keep_rest = set(mid for mid in must_visit_ids)          # restoran wajib tetap
            for eid in rest_sorted["entity_id"]:
                if len(keep_rest) >= max_meals and eid not in keep_rest:
                    continue
                keep_rest.add(eid)
            reco = reco[(~is_rest) | (reco["entity_id"].isin(keep_rest))].reset_index(drop=True)

    result.recommendations = reco
    result.stages.append(StageStatus("Recommendation (nb11)", mode, detail, time.perf_counter() - t0))

    # mode HEMAT: urutkan tempat murah/gratis ke atas (tetap jaga kualitas via skor asli).
    # Tak membuang tempat bagus, hanya memprioritaskan yg hemat agar muat budget.
    if budget_fit and profile_df is not None and len(reco):
        price_map = {}
        if "price_min_idr" in profile_df.columns:
            pm = profile_df[["entity_id", "price_min_idr"]].dropna(subset=["entity_id"])
            price_map = dict(zip(pm["entity_id"],
                                 pd.to_numeric(pm["price_min_idr"], errors="coerce").fillna(0)))
        reco = reco.assign(_cost=reco["entity_id"].map(price_map).fillna(0))
        reco = reco.sort_values("_cost", kind="stable").drop(columns="_cost").reset_index(drop=True)
        result.recommendations = reco

    # ---- Budget adaptif + base camp ---------------------------------------------
    # cari harga penginapan termurah NYATA dari data (floor cost)
    cheapest_lodging = None
    if profile_df is not None and len(profile_df):
        lodg = profile_df[(profile_df["entity_type"] == "lodging")
                          & (profile_df["price_min_idr"].notna())]
        if len(lodg):
            cheapest_lodging = int(lodg["price_min_idr"].astype("Float64").astype(float).min())
    plan = lodging.split_budget(q.budget_idr, days, prefs.meals_per_day,
                                prefs.lodging_included_in_budget,
                                cheapest_lodging_idr=cheapest_lodging,
                                lodging_override=prefs.lodging_alloc_override,
                                activities_override=prefs.activities_alloc_override)
    result.budget_plan = plan
    # base camp: dicari kapan pun user BELUM punya penginapan & trip menginap (days>1),
    # TERLEPAS dari apakah budget termasuk/terpisah. "Terpisah" hanya mengubah apakah
    # harganya dipotong dari budget aktivitas — bukan apakah base camp dicarikan.
    if not prefs.has_lodging and days > 1 and profile_df is not None:
        # target harga penginapan/malam = alokasi penginapan dibagi malam (sepadan budget)
        per_night = None
        if plan is not None and plan.nights > 0 and plan.lodging_alloc > 0:
            per_night = plan.lodging_alloc // max(1, plan.nights)
        # profil dgn nama (utk tampilkan nama penginapan di timeline)
        prof_named = profile_df
        if "display_name" not in profile_df.columns and art is not None:
            prof_named = profile_df.merge(
                art["entity_core"][["entity_id", "display_name"]], on="entity_id", how="left")
        result.base_camp = lodging.pick_base_camp(reco, prof_named, per_night,
                                                  anchor_id, matrix_df)

    # ---- Batas jarak: saring tempat terlalu jauh dari base camp (tekan ongkos) ---
    # Default MAX_KM_FROM_BASECAMP (40 km); user bisa atur. AMAN: hanya membuang tempat jauh
    # SELAMA tiap tipe (wisata & restoran) masih cukup utk mengisi semua hari. Tak pernah
    # mengorbankan kelengkapan trip demi jarak. Must-visit menembus batas.
    if result.base_camp is not None and matrix_df is not None and len(reco):
        bc_id = result.base_camp.get("entity_id")
        max_km = prefs.max_distance_km or config.MAX_KM_FROM_BASECAMP
        dd = matrix_df[(matrix_df["from_entity_id"] == bc_id)
                       & (matrix_df["mode"] != "unreachable")]
        dist_bc = dd.set_index("to_entity_id")["network_km"].to_dict()
        rdist = reco["entity_id"].map(dist_bc).fillna(9999)
        must_set = set(must_visit_ids or [])

        # kebutuhan minimal PER TIPE agar trip lengkap (dgn cadangan)
        need_attr = max(days * 3, 6)     # ~3 wisata/hari + cadangan utk nb12 memilih
        need_rest = max(days * 2, 3)     # ~2 makan/hari + cadangan

        def _keep_near_by_type(df, etype, need):
            sub = df[df["entity_type"] == etype].copy()
            if len(sub) <= need:
                return sub                                   # sudah sedikit -> jgn buang
            sub = sub.assign(_d=rdist.loc[sub.index])
            near = sub[(sub["_d"] <= max_km) | sub["entity_id"].isin(must_set)]
            if len(near) >= need:
                return near.drop(columns="_d")               # cukup yg dekat -> pakai itu
            # kurang: ambil yg terdekat sampai memenuhi kebutuhan (jangan sampai kurang)
            return sub.sort_values("_d").head(need).drop(columns="_d")

        kept_attr = _keep_near_by_type(reco, "attraction", need_attr)
        kept_rest = _keep_near_by_type(reco, "restaurant", need_rest)
        kept_other = reco[~reco["entity_type"].isin(["attraction", "restaurant"])]
        new_reco = pd.concat([kept_attr, kept_rest, kept_other])
        # pertahankan urutan skor asli
        new_reco = new_reco.loc[[i for i in reco.index if i in set(new_reco.index)]]
        result.n_far_dropped = int(len(reco) - len(new_reco))
        reco = new_reco.reset_index(drop=True)
        result.recommendations = reco

    # ---- Tahap 3: Itinerary (nb12) ----------------------------------------------
    t0 = time.perf_counter()
    # gerbang jadi origin hari-1 (nb12 memakai origin_id sbg jangkar hari pertama).
    # overnight, jendela jam, must-visit, & avoid_ferry kini mengalir dari parser/percakapan.
    iq = ItineraryQuery(days=days, avoid_ferry=avoid_ferry_eff, origin_id=anchor_id,
                        overnight=overnight_eff, start_hour=start_hour_eff,
                        end_hour=end_hour_eff,
                        must_visit=[m for m in must_visit_ids if m in set(reco["entity_id"])])
    if art is not None:
        itin, meta, detail = _try_real_itin(reco, iq, art)
        mode = "real" if itin is not None else "dummy"
    else:
        itin, meta, detail, mode = None, {}, "artifact tak tersedia", "dummy"
    if itin is None:
        itin, meta = dummy.dummy_itinerary(reco, days=days)

    itin = costing.add_cost_column(itin, profile_df)
    # rapikan makan: buang duplikat + maksimal `meals_target` restoran/hari + tak beruntun
    itin = _enforce_meals(itin, meals_target, must_visit_ids)
    # terapkan gaya perjalanan: batasi stop/hari (Santai 3, Seimbang 5, Padat tanpa batas)
    from core import travel_style as _ts
    itin, n_dropped_style = _ts.apply_style_cap(itin, travel_style)
    if n_dropped_style > 0:
        meta = dict(meta)
        meta["style_dropped"] = n_dropped_style
        meta["travel_style"] = travel_style
    if dest_kab:
        meta = dict(meta); meta["destination_kabupaten"] = dest_kab
    result.itinerary = itin
    result.itinerary_meta = meta

    # --- ONGKOS TRANSPORT (feri tarif data + estimasi darat per km) --------------
    from core import transport_cost as _tc
    mode_eff = (transport or (result.transport_suggestion or {}).get("recommended") or "Mobil")
    grp_eff = result.group_size or prefs.group_size or 1
    tsum = _tc.summarize(itin, parsed.origin_name, parsed.origin_distance_km,
                         mode_eff, grp_eff, round_trip=True,
                         base_camp_id=(result.base_camp or {}).get("entity_id"))
    itin = tsum["itinerary"]                 # kini punya kolom transport_cost_idr
    result.itinerary = itin
    result.transport = tsum
    transport_mid = tsum["total_mid"]

    # biaya penginapan base camp ikut dihitung ke total, KECUALI budget terpisah / trip 1 hari.
    lodging_total = 0
    if (result.base_camp is not None and overnight_eff
            and prefs.lodging_included_in_budget):
        ppn = result.base_camp.get("price_per_night")
        nights = max(0, days - 1)
        if ppn:
            lodging_total = int(ppn) * nights
    result.budget = costing.budget_summary(itin, q.budget_idr, lodging_total=lodging_total,
                                           transport_total=transport_mid)
    result.stages.append(StageStatus("Itinerary (nb12)", mode, detail, time.perf_counter() - t0))

    # ---- Companion (nb13, Sprint 2) — weather + opportunity + decision ------------
    if art is not None and len(itin) > 0:
        try:
            from datetime import datetime
            from companion.travel_state import TravelState
            from companion.companion_service import run_companion
            from companion.weather_monitor import WeatherError

            allstops = list(itin["entity_id"])
            trip_date = prefs.departure_date or datetime.now().date().isoformat()
            state = TravelState(
                current_time=datetime.now(),
                current_location=anchor_id or (allstops[0] if allstops else None),
                completed_stops=[], remaining_stops=allstops,
                remaining_budget=(plan.activities_alloc if plan and not plan.insufficient else q.budget_idr),
                gateway=anchor_id,
                basecamp=(result.base_camp["entity_id"] if result.base_camp else None),
                transport_mode=transport)
            try:
                result.companion = run_companion(
                    itin, state, art["profile"], art["matrix"], art["node_registry"],
                    art["entity_core"], date_iso=trip_date,
                    fetch_weather=True)
            except WeatherError as we:
                result.weather_error = str(we)
                # tetap jalankan companion tanpa weather (opportunity & timeline tetap ada)
                result.companion = run_companion(
                    itin, state, art["profile"], art["matrix"], art["node_registry"],
                    art["entity_core"], date_iso=trip_date,
                    fetch_weather=False)
        except Exception as e:  # noqa: BLE001 — companion opsional, jangan gagalkan trip
            result.weather_error = f"Companion tak dapat dijalankan: {e}"

    return result
