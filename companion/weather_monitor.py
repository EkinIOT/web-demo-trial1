"""companion/weather_monitor.py — Open-Meteo forecast + weather risk (Sprint 2).

Weather Risk = Rain Probability × Activity Sensitivity.
- Rain Probability: dari Open-Meteo API (hourly), per (lat, lon, jam kunjungan).
- Activity Sensitivity: diturunkan dari NAMA entity (terverifikasi 62% match) + fallback tipe.

Forecast = SINYAL, bukan perintah. Modul ini hanya MENGHITUNG risk; keputusan ada di
decision_engine. Bila API gagal, RAISE error jelas — TIDAK fallback ke data karangan.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

# ---------------------------------------------------------------- sensitivity (nama->kelas)
# Diturunkan dari nama entity (terverifikasi thd data nyata). Outdoor paling sensitif hujan.
_OUTDOOR_KW: tuple[str, ...] = (
    "air terjun", "bukit", "pantai", "danau", "gunung", "puncak", "taman", "hutan",
    "sawah", "kebun", "tao", "aek", "pemandian", "hot spring", "geosite", "pulau",
    "lembah", "sipinsur", "holbung", "waterfall", "hill", "beach", "view", "panorama",
)
_INDOOR_KW: tuple[str, ...] = (
    "museum", "galeri", "gallery", "mall", "pusat", "gedung", "rumah adat",
    "tomb", "makam", "gereja", "masjid", "vihara", "monumen", "monument",
)

SENSITIVITY: dict[str, float] = {"outdoor": 1.0, "mixed": 0.5, "indoor": 0.1}
_TYPE_FALLBACK: dict[str, str] = {
    "attraction": "outdoor", "restaurant": "mixed", "lodging": "indoor",
}

OPEN_METEO_URL: str = "https://api.open-meteo.com/v1/forecast"
WEATHER_TIMEOUT_S: float = 15.0
# Open-Meteo forecast gratis: maksimal 16 hari ke depan (batas sains cuaca, bukan API).
FORECAST_MAX_DAYS_AHEAD: int = 16


def is_forecast_available(target_date_iso: str, today_iso: str) -> tuple[bool, str]:
    """Cek apakah tanggal masih dalam jangkauan ramalan (<=16 hari ke depan).

    Kembalikan (tersedia, alasan). Dipakai untuk MENGHINDARI panggilan API sia-sia
    dan menampilkan pesan jujur alih-alih angka karangan.
    """
    from datetime import date
    try:
        t = date.fromisoformat(target_date_iso)
        now = date.fromisoformat(today_iso)
    except ValueError as e:
        return False, f"tanggal tak valid: {e}"
    delta = (t - now).days
    if delta < 0:
        return False, "tanggal sudah lewat"
    if delta > FORECAST_MAX_DAYS_AHEAD:
        return False, (f"Cuaca belum bisa diramal untuk tanggal sejauh ini "
                       f"({delta} hari ke depan; ramalan hanya tersedia "
                       f"hingga {FORECAST_MAX_DAYS_AHEAD} hari).")
    return True, ""


def classify_activity(display_name: str, entity_type: str) -> str:
    """Kelas sensitivitas cuaca: outdoor/mixed/indoor. Nama dulu, fallback tipe."""
    n = str(display_name).lower()
    if any(k in n for k in _OUTDOOR_KW):
        return "outdoor"
    if any(k in n for k in _INDOOR_KW):
        return "indoor"
    return _TYPE_FALLBACK.get(entity_type, "mixed")


def activity_sensitivity(display_name: str, entity_type: str) -> float:
    """Nilai sensitivitas cuaca 0.1..1.0."""
    return SENSITIVITY[classify_activity(display_name, entity_type)]


@dataclass
class WeatherForecast:
    """Forecast satu titik-jam."""
    latitude: float
    longitude: float
    hour_iso: str
    rain_probability: float   # 0..1
    temperature_c: float | None = None


class WeatherError(RuntimeError):
    """Gagal mengambil forecast — dilempar agar TIDAK ada fallback diam-diam."""


def fetch_forecast(latitude: float, longitude: float, date_iso: str) -> dict[int, float]:
    """Ambil probabilitas hujan per JAM utk satu tanggal. Kembalikan {jam: prob 0..1}.

    RAISE WeatherError bila API gagal — tak ada data karangan.
    """
    params = (
        f"?latitude={latitude:.4f}&longitude={longitude:.4f}"
        f"&hourly=precipitation_probability&start_date={date_iso}&end_date={date_iso}"
        f"&timezone=Asia%2FBangkok"
    )
    url = OPEN_METEO_URL + params
    try:
        with urllib.request.urlopen(url, timeout=WEATHER_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise WeatherError(f"Gagal ambil forecast Open-Meteo: {e}") from e

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    probs = hourly.get("precipitation_probability", [])
    if not times or not probs:
        raise WeatherError("Respons Open-Meteo tak memuat precipitation_probability.")

    out: dict[int, float] = {}
    for t, p in zip(times, probs):
        hh = int(t.split("T")[1].split(":")[0])
        out[hh] = (float(p) / 100.0) if p is not None else 0.0
    return out


def weather_risk(rain_prob: float, display_name: str, entity_type: str) -> float:
    """Weather Risk = rain_prob × activity_sensitivity. 0..1."""
    return float(rain_prob) * activity_sensitivity(display_name, entity_type)
