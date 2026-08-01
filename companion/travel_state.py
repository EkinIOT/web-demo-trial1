"""companion/travel_state.py — status perjalanan langsung (Sprint 2).

TravelState = potret kondisi user SAAT INI selama perjalanan. Notebook 13 membaca ini
untuk memutuskan apakah perlu bicara/bertindak. TIDAK menghitung ulang rekomendasi —
hanya melacak posisi, waktu, budget, dan progres.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class TravelState:
    """Kondisi perjalanan langsung. Semua field mencerminkan MOMEN sekarang.

    current_time     : waktu sekarang (menentukan slot mana sudah/belum terjadi).
    current_location : entity_id lokasi user sekarang (atau gateway/basecamp).
    current_stop     : indeks stop yang sedang/baru dikunjungi (None = belum mulai).
    remaining_budget : sisa budget aktivitas (Rp).
    completed_stops  : entity_id yang SUDAH dikunjungi (tak bisa diubah lagi).
    remaining_stops  : entity_id yang BELUM dikunjungi (boleh diadaptasi).
    transport_mode   : moda transport user.
    gateway          : entity_id gerbang masuk (jangkar hari-1).
    basecamp         : entity_id base camp (jangkar hari-2+), None bila tak ada.
    replans_today    : berapa kali itinerary sudah diubah hari ini (change budget).
    interruptions_today : berapa kali AI sudah bicara hari ini (interruption budget).
    """
    current_time: datetime
    current_location: str | None = None
    current_stop: int | None = None
    remaining_budget: int | None = None
    completed_stops: list[str] = field(default_factory=list)
    remaining_stops: list[str] = field(default_factory=list)
    transport_mode: str = "Mobil"
    gateway: str | None = None
    basecamp: str | None = None
    replans_today: int = 0
    interruptions_today: int = 0

    def has_started(self) -> bool:
        """True bila user sudah mulai bergerak (ada stop selesai atau current_stop diset)."""
        return self.current_stop is not None or len(self.completed_stops) > 0

    def is_stop_mutable(self, entity_id: str) -> bool:
        """Stop boleh diadaptasi HANYA bila belum dikunjungi (masa lalu tak bisa diubah)."""
        return entity_id in self.remaining_stops and entity_id not in self.completed_stops
