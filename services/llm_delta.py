"""services/llm_delta.py — parser perubahan preferensi berbasis LLM (Adaptif B).

Mengubah pesan bebas ("saya tidak mau naik fery", "eh sekalian nambah sehari dong")
menjadi DELTA preferensi terstruktur (JSON). Tahan terhadap variasi kalimat & typo,
tak seperti regex. Memakai endpoint OpenAI-compatible yang SAMA dengan nb10
(config.LLM_*), lewat urllib (tanpa dependency baru).

Bila key kosong / API gagal / JSON tak valid -> kembalikan None, dan pemanggil
(conversation.apply_message) jatuh ke parser regex deterministik.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from core import config

# nilai enum yang boleh dikembalikan LLM (dijaga agar konsisten dgn sistem)
_TRANSPORT = ("Motor", "Mobil", "Travel", "Bus", "Jalan kaki")
_STYLE = ("Santai", "Seimbang", "Padat")
_GATEWAY = ("parapat", "balige", "pangururan", "tarutung")
_KABUPATEN = ("Dairi", "Humbang Hasundutan", "Samosir", "Simalungun",
              "Tapanuli Utara", "Toba")

_SYSTEM = (
    "Anda mesin pengubah preferensi perjalanan Danau Toba. Input: STATE trip saat ini "
    "dan satu pesan user (bahasa Indonesia bebas, mungkin typo/slang). Tugas: keluarkan "
    "HANYA JSON berisi NILAI AKHIR (absolut) untuk field yang user ingin ubah, dan null "
    "untuk yang tidak disinggung. Untuk perubahan relatif (mis. 'tambah semalam'), hitung "
    "dari STATE lalu kembalikan nilai absolutnya (mis. days lama 2 -> days 3, overnight true).\n"
    "Field JSON: {\n"
    f'  "transport": salah satu {list(_TRANSPORT)} atau null,\n'
    '  "avoid_ferry": true/false/null,   // "tidak mau naik ferry/kapal" -> true\n'
    '  "budget_idr": integer rupiah atau null,\n'
    '  "days": integer atau null,\n'
    '  "overnight": true/false/null,     // menginap atau tidak\n'
    '  "start_hour": "HH:MM" atau null,\n'
    '  "end_hour": "HH:MM" atau null,\n'
    '  "group_size": integer atau null,\n'
    f'  "gateway_key": salah satu {list(_GATEWAY)} atau null,\n'
    f'  "travel_style": salah satu {list(_STYLE)} atau null,\n'
    f'  "exclude_kabupaten": daftar dari {list(_KABUPATEN)} yang ingin DIKECUALIKAN (boleh []),\n'
    '  "allow_kabupaten": daftar kabupaten yang tadinya dikecualikan tapi kini BOLEH lagi (boleh []),\n'
    '  "avoid_places": daftar nama kota/area (bukan kabupaten) yang dihindari (boleh []),\n'
    '  "add_places": daftar NAMA tempat yang ingin DITAMBAHKAN dikunjungi (boleh []),\n'
    '  "remove_places": daftar NAMA tempat yang ingin DIBATALKAN (boleh [])\n'
    "}\n"
    "Jangan menambah teks apa pun di luar JSON. Jangan pakai markdown."
)


def llm_available() -> bool:
    """True bila key LLM tersedia (mode nyata)."""
    return bool(config.LLM_API_KEY)


def _chat(messages: list[dict]) -> str | None:
    """Panggil chat completions OpenAI-compatible. Kembalikan teks balasan atau None."""
    url = config.LLM_BASE_URL.rstrip("/") + "/chat/completions"
    body = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": 400,
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {config.LLM_API_KEY}")
    try:
        with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["choices"][0]["message"]["content"]
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError,
            json.JSONDecodeError):
        return None


def _clean_json(text: str) -> dict | None:
    """Ambil objek JSON dari balasan LLM (buang pagar ```json bila ada)."""
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    # ambil dari '{' pertama sampai '}' terakhir agar tahan teks pengapit
    a, b = t.find("{"), t.rfind("}")
    if a != -1 and b != -1 and b > a:
        t = t[a:b + 1]
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


_ORIGIN_SYSTEM = (
    "Anda menganalisis pesan wisata Danau Toba (bahasa Indonesia, mungkin typo/slang). "
    "Tentukan TITIK ASAL keberangkatan user (biasanya setelah 'dari', 'berangkat dari', "
    "'titik awal', 'asal', 'posisi/berada/tinggal di') — BUKAN tujuan (setelah 'ke'/'menuju'). "
    "Beri juga perkiraan koordinat lintang/bujur kota/tempat asal itu (desimal), dan tujuan "
    "bila user menyebut 'ke <tempat/kabupaten>'. Keluarkan HANYA JSON:\n"
    '{ "origin_name": string|null, "origin_lat": number|null, "origin_lon": number|null, '
    '"origin_is_landmark": true/false, "destination": string|null }\n'
    "origin_name null bila user tak menyebut asal. Jangan menambah teks di luar JSON."
)


def extract_origin(text: str) -> dict | None:
    """Ekstrak asal (+koordinat) & tujuan dari prompt memakai LLM. None bila gagal.

    Kembalikan dict: {origin_name, origin_lat, origin_lon, origin_is_landmark, destination}.
    Pemanggil memverifikasi koordinat: bila nama asal dikenal di data lokal, koordinat lokal
    yang dipakai (lebih tepat); koordinat LLM hanya untuk kota di luar daftar.
    """
    if not llm_available():
        return None
    raw = _chat([{"role": "system", "content": _ORIGIN_SYSTEM},
                 {"role": "user", "content": text.strip()}])
    if raw is None:
        return None
    return _clean_json(raw)


_UNDERSTAND_SYSTEM = (
    "Anda asisten perjalanan Danau Toba. Pahami DULU maksud user (bahasa Indonesia bebas, "
    "boleh typo/slang), lalu keluarkan HANYA satu objek JSON (tanpa markdown, tanpa teks lain).\n"
    "Anda menerima STATE trip saat ini dan satu pesan user. Untuk perubahan relatif "
    "('tambah semalam'), hitung dari STATE dan kembalikan NILAI AKHIR absolut.\n\n"
    "Skema JSON:\n"
    "{\n"
    '  "understood": "satu kalimat: Saya paham Anda ingin ...",\n'
    '  "intent_type": "change" | "question_weather" | "question_other" | "undo" | "reset" | "smalltalk" | "unsupported",\n'
    '  "reply": "jawaban singkat bila intent question/smalltalk, selain itu null",\n'
    '  "changes": {\n'
    f'     "transport": {list(_TRANSPORT)}|null, "avoid_ferry": true|false|null,\n'
    '     "budget_idr": int|null, "budget_is_per_person": true|false|null,\n'
    '     "days": int|null, "overnight": true|false|null,\n'
    '     "start_hour": "HH:MM"|null, "end_hour": "HH:MM"|null,\n'
    '     "group_size": int|null, "meals_per_day": int|null,\n'
    '     "departure_date": "YYYY-MM-DD"|null, "has_lodging": true|false|null,\n'
    f'     "gateway_key": {list(_GATEWAY)}|null, "travel_style": {list(_STYLE)}|null,\n'
    f'     "exclude_kabupaten": (subset {list(_KABUPATEN)}), "allow_kabupaten": [...],\n'
    '     "avoid_places": [nama area/kota], "add_places": [nama tempat], "remove_places": [nama tempat],\n'
    '     "lodging_type": "hotel"|"homestay"|"villa"|"dekat danau"|null,\n'
    '     "cuisine_prefs": [mis. "lokal","batak","seafood","halal","vegetarian"],\n'
    '     "themes": [mis. "alam","budaya","religi","foto","healing","petualangan","edukasi"],\n'
    '     "crowd": "ramai"|"sepi"|null,\n'
    '     "want_hidden_gem": true|false|null,   // user minta tempat tersembunyi/sepi/anti-mainstream/healing\n'
    '     "best_only": true|false|null          // user minta "yang terbaik/teratas/populer" -> true\n'
    "  },\n"
    '  "unsupported": [ {"minta": "...", "alasan": "...", "alternatif": "..."} ]\n'
    "}\n\n"
    "Aturan: isi hanya field yang user maksud; sisanya null / []. Bila user minta hal di luar "
    "kemampuan data (jam buka tempat, sertifikasi halal resmi, ketersediaan kamar real-time, "
    "pesan/booking tiket, kota di luar Sumatera Utara, cuaca >16 hari) -> jangan mengarang; "
    "taruh di 'unsupported' dengan alternatif yang jujur, dan set intent_type 'unsupported' "
    "bila itu inti pesan. Bila user hanya bertanya cuaca -> intent_type 'question_weather'. "
    "Bila 'best_only' true, jangan set want_hidden_gem."
)


def understand(message: str, state: dict) -> dict | None:
    """Pahami pesan user secara utuh (LLM). Kembalikan paket dict atau None bila gagal.

    Paket: {understood, intent_type, reply, changes{...}, unsupported[...]}.
    Pemanggil (conversation.apply_message) menerapkan changes, menjawab pertanyaan,
    dan menyampaikan 'unsupported' secara jujur.
    """
    if not llm_available():
        return None
    user = ("STATE trip saat ini:\n" + json.dumps(state, ensure_ascii=False)
            + "\n\nPesan user:\n" + message.strip())
    raw = _chat([{"role": "system", "content": _UNDERSTAND_SYSTEM},
                 {"role": "user", "content": user}])
    if raw is None:
        return None
    obj = _clean_json(raw)
    if obj is None or "changes" not in obj:
        return None
    obj.setdefault("intent_type", "change")
    obj.setdefault("understood", "")
    obj.setdefault("reply", None)
    obj.setdefault("unsupported", [])
    return obj


def parse_delta(message: str, state: dict) -> dict | None:
    """Kompat lama: kembalikan hanya bagian 'changes' dari understand()."""
    pkt = understand(message, state)
    return pkt.get("changes") if pkt else None
