"""companion/decision_engine.py — tangga Minimal Disruption (Sprint 2).

Notebook 13 TIDAK langsung mengubah itinerary. Ia memilih perubahan TERKECIL:

  Level 0  No Action        — risk rendah / tak ada perbaikan berarti
  Level 1  Inform           — beri tahu, tak ubah apa pun
  Level 2  Offer Opportunity— tawarkan peluang (butuh persetujuan user)
  Level 3  Swap nearby stop — tukar urutan stop terdekat (reversibel, kecil)
  Level 4  Replan remaining — susun ulang sisa hari (besar, butuh persetujuan)

CHANGE BUDGET: MAX_REPLANNING_PER_DAY membatasi perubahan/hari. Lewat batas -> hanya
informasi (Level 1), tak mengubah lagi. Deterministik, tanpa LLM.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from .travel_state import TravelState

# ---------------------------------------------------------------- konfigurasi
MAX_REPLANNING_PER_DAY: int = 2
# ambang weather risk memicu tiap level (risk = rain × sensitivity, 0..1)
RISK_INFORM: float = 0.3          # >= ini: minimal beri tahu
RISK_ACT: float = 0.5            # >= ini: pertimbangkan swap/opportunity
RISK_REPLAN: float = 0.7         # >= ini: pertimbangkan replan (bila swap tak cukup)


class DecisionLevel(IntEnum):
    NO_ACTION = 0
    INFORM = 1
    OFFER_OPPORTUNITY = 2
    SWAP = 3
    REPLAN = 4


@dataclass
class Decision:
    """Hasil keputusan companion."""
    level: DecisionLevel
    trigger: str                 # apa yang memicu (mis. "hujan 82% di air terjun")
    action_summary: str          # ringkas tindakan
    target_entity: str | None = None
    swap_with: str | None = None
    requires_confirmation: bool = False
    factors: list[str] = None    # faktor utk explanation engine

    def __post_init__(self):
        if self.factors is None:
            self.factors = []


def decide(state: TravelState, at_risk_stop: str | None, risk: float,
           risk_stop_name: str, rain_prob: float,
           has_swap_candidate: bool, has_opportunity: bool,
           swap_is_free: bool = True) -> Decision:
    """Pilih level terkecil yang tepat. Menghormati change budget.

    at_risk_stop : entity_id stop berisiko cuaca (None = tak ada risiko).
    risk         : weather risk 0..1. has_swap_candidate: ada stop indoor utk ditukar?
    has_opportunity: ada opportunity tersedia? swap_is_free: swap tak menambah jarak?
    """
    # CHANGE BUDGET: sudah lewat batas -> hanya informasi, tak mengubah
    over_change_budget = state.replans_today >= MAX_REPLANNING_PER_DAY

    # tak ada risiko berarti -> No Action (atau opportunity bila ada & user mampu)
    if at_risk_stop is None or risk < RISK_INFORM:
        if has_opportunity and not over_change_budget:
            return Decision(
                level=DecisionLevel.OFFER_OPPORTUNITY,
                trigger="kondisi baik, ada peluang searah",
                action_summary="Menawarkan peluang wisata tambahan",
                requires_confirmation=True,
                factors=["cuaca aman", "peluang searah & sesuai budget"])
        return Decision(level=DecisionLevel.NO_ACTION, trigger="tak ada risiko berarti",
                        action_summary="Tidak ada tindakan diperlukan",
                        factors=["weather risk rendah"])

    # ada risiko: bangun faktor
    factors = [f"peluang hujan {rain_prob:.0%} pada slot {risk_stop_name}",
               f"weather risk {risk:.2f}"]

    # risk sedang: informasi + (bila mampu) swap kecil
    if risk < RISK_ACT:
        return Decision(level=DecisionLevel.INFORM, trigger=f"hujan sedang di {risk_stop_name}",
                        action_summary=f"Info: bawa payung, {risk_stop_name} berisiko hujan",
                        target_entity=at_risk_stop, factors=factors)

    # risk tinggi: coba swap dulu (perubahan kecil, reversibel) bila belum lewat change budget
    if has_swap_candidate and swap_is_free and not over_change_budget:
        factors.append("ada stop indoor terdekat untuk ditukar")
        factors.append("penukaran tidak menambah jarak")
        return Decision(level=DecisionLevel.SWAP, trigger=f"hujan tinggi di {risk_stop_name}",
                        action_summary=f"Tukar urutan agar {risk_stop_name} dihindari saat hujan",
                        target_entity=at_risk_stop, requires_confirmation=False,
                        factors=factors)

    # risk sangat tinggi & swap tak cukup & masih ada change budget -> replan
    if risk >= RISK_REPLAN and not over_change_budget:
        factors.append("penukaran sederhana tak memadai")
        return Decision(level=DecisionLevel.REPLAN, trigger=f"hujan berat di {risk_stop_name}",
                        action_summary="Cuaca berisiko tinggi — disarankan menyesuaikan urutan kunjungan hari ini",
                        target_entity=at_risk_stop, requires_confirmation=True, factors=factors)

    # fallback: bila lewat change budget atau tak ada opsi -> hanya informasi
    if over_change_budget:
        factors.append(f"batas perubahan harian tercapai ({MAX_REPLANNING_PER_DAY}x)")
    return Decision(level=DecisionLevel.INFORM, trigger=f"hujan di {risk_stop_name}",
                    action_summary=f"Info: {risk_stop_name} berisiko hujan; siapkan payung",
                    target_entity=at_risk_stop, factors=factors)
