"""core/prompt_extract.py — ekstraksi deterministik dari teks prompt.

Menangkap budget, durasi (hari/malam), jumlah orang dari bahasa natural TANPA LLM
(regex + kata kunci). Dipakai agar prompt jadi input utama: field yang tak diisi user
di sidebar diambil dari sini.
"""
from __future__ import annotations

import re


def extract_budget(text: str) -> int | None:
    """Tangkap budget rupiah dari teks. Kembalikan int IDR atau None.

    Menangani: 'Rp500.000', 'Rp 500rb', '500 ribu', 'Rp1.500.000 - 2.000.000' (ambil bawah),
    '1,5 juta', '2jt'. Untuk rentang, ambil batas BAWAH (konservatif).
    """
    t = text.lower().replace(",", ".")

    # pola 'juta'/'jt': "1.5 juta", "2 jt"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:juta|jt)", t)
    juta_vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:juta|jt)", t)]
    if juta_vals:
        return int(min(juta_vals) * 1_000_000)

    # pola 'ribu'/'rb': "500 ribu", "300rb"
    ribu_vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:ribu|rb)", t)]
    if ribu_vals:
        return int(min(ribu_vals) * 1_000)

    # pola angka penuh dgn pemisah ribuan: "rp500.000", "rp 1.500.000"
    # ambil semua angka yg terlihat seperti rupiah (>=1000 setelah hapus titik)
    candidates = []
    for m in re.finditer(r"rp\.?\s*([\d\.]+)", t):
        raw = m.group(1).replace(".", "")
        if raw.isdigit() and int(raw) >= 1000:
            candidates.append(int(raw))
    if candidates:
        return min(candidates)   # rentang -> ambil bawah
    return None


def extract_duration_days(text: str) -> int | None:
    """Tangkap durasi dalam HARI dari teks. Kembalikan jumlah hari atau None.

    Menangani: '3 hari 2 malam' -> 3, '1 malam' -> 2 (1 malam = 2 hari),
    '2 hari' -> 2, '5 hari 4 malam' -> 5.
    Prioritas: 'X hari' bila ada; else 'Y malam' -> Y+1 hari.
    """
    t = text.lower()
    m_hari = re.search(r"(\d+)\s*hari", t)
    if m_hari:
        return int(m_hari.group(1))
    m_malam = re.search(r"(\d+)\s*malam", t)
    if m_malam:
        return int(m_malam.group(1)) + 1   # 1 malam = 2 hari
    return None


def extract_group_size(text: str) -> int | None:
    """Tangkap jumlah orang dari teks. Kembalikan jumlah atau None.

    Menangani: 'bersama 5 orang teman' -> 6 (5 teman + diri sendiri),
    'berdua' -> 2, 'ber-4' -> 4, '3 orang' -> 3, 'sendiri' -> 1.
    """
    t = text.lower()
    if "sendiri" in t or "solo" in t:
        return 1
    if "berdua" in t:
        return 2
    if "bertiga" in t:
        return 3
    if "berempat" in t:
        return 4
    if "berlima" in t:
        return 5
    # "bersama N orang teman/kawan" -> N + 1 (diri sendiri)
    m = re.search(r"(?:bersama|dengan|ajak)\s*(\d+)\s*(?:orang\s*)?(?:teman|kawan|sahabat)", t)
    if m:
        return int(m.group(1)) + 1
    # "N orang" langsung
    m2 = re.search(r"(\d+)\s*orang", t)
    if m2:
        return int(m2.group(1))
    return None
