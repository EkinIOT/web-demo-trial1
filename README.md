# DEL AI Travel Assistant — Dashboard (Sprint 1)

Dashboard Streamlit yang **hanya mengorkestrasi** pipeline notebook 10→11→12 dan
menampilkan hasilnya. Sprint 1 belum memuat weather / opportunity / replanning
(tab AI Companion masih placeholder untuk Sprint 2).

## Alur

```
teks user ─▶ nb10 (intent) ─▶ RecommendationQuery
          ─▶ nb11 (Top-K + reasons)
          ─▶ nb12 (itinerary multi-hari)
          ─▶ tab: Travel Plan · Recommendations · Intent · Companion(placeholder)
```

Dashboard **tidak menghitung ulang** apa pun dan **tidak memanggil LLM untuk reasoning** —
ia memanggil fungsi inti notebook lewat *wrapper* (tanpa mengubah notebook asli) dan
menampilkan hasil. Bila artifact / LLM belum tersedia, tiap tahap **jatuh ke data contoh**
yang berbentuk identik, dan UI menandainya jujur (banner + status per-tahap).

## Struktur

```
dashboard/
├── app.py                      # TIPIS: tata letak + orkestrasi
├── components/
│   ├── sidebar.py              # input: query, budget, hari, transport, gaya
│   ├── intent_panel.py         # Tab 3 — hasil nb10
│   ├── recommendation_panel.py # Tab 2 — Top-K nb11 + reasons
│   ├── itinerary_panel.py      # Tab 1 — itinerary nb12 per hari
│   └── companion_panel.py      # Tab 4 — placeholder Sprint 2
├── services/
│   └── pipeline.py             # run_pipeline(): nb10→11→12 + fallback dummy
└── core/
    ├── config.py               # path artifact, domain constants, kredensial LLM (env)
    ├── models.py               # RecommendationQuery / ItineraryQuery (identik notebook)
    ├── loaders.py              # muat artifact parquet (cache)
    ├── dummy.py                # data contoh berbentuk identik pipeline nyata
    ├── nb_exec.py              # eksekusi sel notebook tanpa mengubahnya
    ├── nb_cwd.py               # context CWD agar path '../data' notebook benar
    ├── nb10_wrapper.py         # understand(text) -> RecommendationQuery  (butuh LLM)
    ├── nb11_wrapper.py         # recommend(query, art) -> Top-K DataFrame (butuh artifact)
    └── nb12_wrapper.py         # build(topk, iq, art) -> (itinerary, meta) (butuh artifact)
```

## Menjalankan

```bash
pip install -r requirements.txt

# arahkan ke notebook & artifact nyata (sesuaikan path Anda)
export DEL_NB_DIR=/path/ke/notebooks       # folder berisi 10_*.ipynb, 11_*, 12_*
export DEL_DATA_DIR=/path/ke/data          # folder berisi features/entity/*.parquet
export DEL_NB_CWD=/path/ke/notebooks       # CWD saat notebook dijalankan (agar '../data' benar)

# untuk nb10 (LLM parsing) — opsional; tanpa ini intent memakai fallback
export LLM_API_KEY=...                      # mis. key Gemini
export LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
export LLM_MODEL=gemini-2.5-flash-lite

streamlit run app.py
```

Tanpa env var apa pun, dashboard tetap jalan dalam **mode demo** (semua tahap dummy) —
berguna untuk mengecek tata letak tanpa artifact.

## Variabel lingkungan

| Var | Guna | Bila kosong |
|-----|------|-------------|
| `DEL_NB_DIR` | lokasi notebook `.ipynb` | wrapper nyata gagal → dummy |
| `DEL_DATA_DIR` | lokasi artifact parquet | nb11/12 dummy |
| `DEL_NB_CWD` | CWD saat notebook dijalankan | default `<DEL_DATA_DIR>/../notebooks` |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | nb10 parsing | intent memakai fallback rule-based |

## Catatan desain

- **Wrapper tak mengubah notebook.** `nb_exec` menjalankan sel kode notebook sampai
  sebelum sel validasi/evaluasi berat, lalu mengambil fungsi inti (`understand_query`,
  `recommend_destinations`, `build_itinerary`).
- **Notebook memuat artifact-nya sendiri** via path relatif `../data`; `nb_cwd`
  memastikan CWD benar selama pemanggilan.
- **Kegagalan anggun.** Tiap tahap melaporkan mode (`real`/`dummy`) dan UI menandainya —
  tidak pernah menyamarkan data contoh sebagai hasil nyata.
