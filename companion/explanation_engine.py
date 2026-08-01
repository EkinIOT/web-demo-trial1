"""companion/explanation_engine.py — penjelasan keputusan (Sprint 2).

Setiap keputusan companion HARUS dijelaskan. Modul ini merangkai FAKTOR terstruktur dari
decision_engine menjadi penjelasan yang dapat dibaca — TANPA LLM, murni template
deterministik. Tak menambah fakta baru; hanya menyusun faktor yang sudah dihitung.
"""
from __future__ import annotations

from .decision_engine import Decision, DecisionLevel

_LEVEL_HEADER: dict[DecisionLevel, str] = {
    DecisionLevel.NO_ACTION: "Tidak ada perubahan diperlukan",
    DecisionLevel.INFORM: "Informasi untuk Anda",
    DecisionLevel.OFFER_OPPORTUNITY: "Ada peluang menarik",
    DecisionLevel.SWAP: "Saya sarankan menukar urutan kunjungan",
    DecisionLevel.REPLAN: "Saya sarankan menyesuaikan sisa hari",
}


def explain(decision: Decision) -> dict[str, object]:
    """Rangkai penjelasan terstruktur dari Decision. Kembalikan dict siap-tampil.

    Format: {header, summary, reasons[], level, requires_confirmation}.
    reasons = daftar faktor (bullet) yang mendasari keputusan — apa adanya dari engine.
    """
    header = _LEVEL_HEADER.get(decision.level, "Keputusan")
    reasons = list(decision.factors)

    # tambahkan implikasi tindakan (bukan fakta baru, hanya penjelasan konsekuensi)
    if decision.level == DecisionLevel.SWAP:
        reasons.append("Perubahan ini reversibel dan tidak menghapus destinasi mana pun")
    elif decision.level == DecisionLevel.OFFER_OPPORTUNITY:
        reasons.append("Peluang ini opsional — hanya ditambahkan bila Anda setuju")
    elif decision.level == DecisionLevel.REPLAN:
        # jujur: interaktivitas replanning belum tersedia — beri saran yang bisa user lakukan
        reasons.append("Saran: bawa payung, atau dahulukan destinasi indoor saat jam berisiko hujan")

    return {
        "header": header,
        "summary": decision.action_summary,
        "reasons": reasons,
        "level": int(decision.level),
        "requires_confirmation": decision.requires_confirmation,
        "trigger": decision.trigger,
    }


def explain_opportunity(opp) -> dict[str, object]:
    """Penjelasan mengapa sebuah opportunity ditawarkan (dari Opportunity.reasons)."""
    return {
        "header": f"Peluang: {opp.display_name}",
        "summary": (f"{opp.opp_type.replace('_', ' ').title()} · "
                    f"{opp.detour_km} km dari rute · "
                    f"{'gratis' if opp.est_cost_idr == 0 else f'Rp {opp.est_cost_idr:,}'}"),
        "reasons": opp.reasons,
        "score": opp.score,
    }
