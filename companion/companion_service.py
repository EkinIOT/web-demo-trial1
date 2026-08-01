"""companion/companion_service.py — orkestrasi Notebook 13 (Sprint 2).

Satu fungsi publik: run_companion(). Menyatukan weather → opportunity → decision →
explanation di atas itinerary yang SUDAH jadi (dari nb12). TIDAK menghitung ulang
rekomendasi/ranking/scoring nb11. TIDAK memakai LLM.

Bila weather API gagal, RAISE error jelas (tak ada dummy) — sesuai spesifikasi Sprint 2.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pandas as pd

from core.costing import estimate_visit_cost
from . import decision_engine as de
from . import opportunity_engine as oe
from . import weather_monitor as wm
from .decision_engine import Decision
from .explanation_engine import explain, explain_opportunity
from .travel_state import TravelState


@dataclass
class CompanionResult:
    """Hasil satu siklus companion."""
    decision: Decision
    explanation: dict[str, Any]
    opportunities: list[Any] = field(default_factory=list)
    opportunity_explanations: list[dict] = field(default_factory=list)
    weather_by_stop: dict[str, float] = field(default_factory=dict)  # entity_id -> risk
    weather_note: str | None = None    # pesan bila cuaca tak tersedia (mis. tanggal >16 hari)
    error: str | None = None


def _coord_lookup(node_registry: pd.DataFrame) -> dict[str, tuple[float, float]]:
    """entity_id -> (lat, lon) dari node_registry."""
    ent = node_registry[node_registry["node_type"] == "entity"]
    return {r.ref_id: (float(r.latitude), float(r.longitude))
            for r in ent.itertuples() if pd.notna(r.latitude)}


def run_companion(itinerary: pd.DataFrame, state: TravelState,
                  profile: pd.DataFrame, matrix: pd.DataFrame,
                  node_registry: pd.DataFrame, entity_core: pd.DataFrame,
                  date_iso: str, fetch_weather: bool = True) -> CompanionResult:
    """Jalankan satu siklus companion di atas itinerary nb12.

    fetch_weather=True: ambil forecast nyata Open-Meteo (raise WeatherError bila gagal).
    Kembalikan CompanionResult (keputusan + penjelasan + opportunity).
    """
    prof = profile.merge(entity_core[["entity_id", "display_name"]],
                         on="entity_id", how="left") if "display_name" not in profile.columns else profile
    coords = _coord_lookup(node_registry)

    # cost lookup dari data nyata
    price = {r.entity_id: (getattr(r, "price_min_idr", None), getattr(r, "price_max_idr", None))
             for r in prof.itertuples()}

    def cost_lookup(eid: str, etype: str) -> int:
        pmin, pmax = price.get(eid, (None, None))
        return estimate_visit_cost(etype, pmin, pmax)[0]

    # ---- WEATHER: hitung risk tiap remaining stop -------------------------------
    weather_by_stop: dict[str, float] = {}
    worst_stop, worst_risk, worst_rain, worst_name = None, 0.0, 0.0, ""
    weather_note: str | None = None
    name_lookup = dict(zip(prof["entity_id"], prof.get("display_name", prof["entity_id"])))
    type_lookup = dict(zip(prof["entity_id"], prof["entity_type"]))

    # cek jangkauan ramalan: bila tanggal >16 hari, jangan panggil API (jujur, hemat)
    from datetime import date
    today_iso = date.today().isoformat()
    available, range_reason = wm.is_forecast_available(date_iso, today_iso)
    if fetch_weather and not available:
        fetch_weather = False
        weather_note = range_reason

    if fetch_weather:
        # cache forecast per koordinat (banyak stop bisa dekat)
        forecast_cache: dict[tuple, dict] = {}
        rem = itinerary[itinerary["entity_id"].isin(state.remaining_stops)] if len(itinerary) else itinerary
        for r in rem.itertuples():
            eid = r.entity_id
            if eid not in coords:
                continue
            lat, lon = coords[eid]
            key = (round(lat, 2), round(lon, 2))
            if key not in forecast_cache:
                forecast_cache[key] = wm.fetch_forecast(lat, lon, date_iso)  # raise bila gagal
            # jam kunjungan dari arrive_time
            arrive = getattr(r, "arrive_time", "12:00")
            hh = int(str(arrive).split(":")[0])
            rain = forecast_cache[key].get(hh, 0.0)
            name = name_lookup.get(eid, eid)
            risk = wm.weather_risk(rain, name, type_lookup.get(eid, ""))
            weather_by_stop[eid] = round(risk, 3)
            if risk > worst_risk:
                worst_stop, worst_risk, worst_rain, worst_name = eid, risk, rain, name

    # ---- OPPORTUNITY: cari dari lokasi sekarang ---------------------------------
    next_stop = state.remaining_stops[0] if state.remaining_stops else None
    time_left = _minutes_until_end(state, itinerary)
    opportunities = oe.find_opportunities(
        prof, matrix, current_location=state.current_location or state.gateway or "",
        next_stop=next_stop, remaining_budget=state.remaining_budget,
        time_left_min=time_left, already_planned=set(itinerary["entity_id"]) if len(itinerary) else set(),
        cost_lookup=cost_lookup, top_n=3)

    # ---- SWAP candidate: ada stop indoor di sisa hari utk ditukar? --------------
    has_swap = False
    if worst_stop is not None:
        for eid in state.remaining_stops:
            if eid == worst_stop:
                continue
            cls = wm.classify_activity(name_lookup.get(eid, ""), type_lookup.get(eid, ""))
            if cls == "indoor":
                has_swap = True
                break

    # ---- DECISION ---------------------------------------------------------------
    decision = de.decide(
        state, at_risk_stop=worst_stop, risk=worst_risk, risk_stop_name=worst_name,
        rain_prob=worst_rain, has_swap_candidate=has_swap,
        has_opportunity=len(opportunities) > 0)

    explanation = explain(decision)
    opp_expl = [explain_opportunity(o) for o in opportunities]

    return CompanionResult(
        decision=decision, explanation=explanation, opportunities=opportunities,
        opportunity_explanations=opp_expl, weather_by_stop=weather_by_stop,
        weather_note=weather_note)


def _minutes_until_end(state: TravelState, itinerary: pd.DataFrame,
                       end_hour: int = 18) -> int:
    """Sisa menit sampai hari berakhir (default 18:00) dari current_time."""
    now = state.current_time
    end_min = end_hour * 60
    now_min = now.hour * 60 + now.minute
    return max(0, end_min - now_min)
