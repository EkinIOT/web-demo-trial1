"""core/gateways.py — gerbang masuk kawasan Danau Toba.

User memilih gerbang masuk dari daftar pendek (bukan menebak titik awal). Tiap gerbang
diwakili ENTITY JANGKAR nyata (terverifikasi terhubung ke 321 tempat di travel_matrix),
sehingga jarak dari gerbang bisa dihitung. User melihat nama gerbang yang dikenal; sistem
memakai entity jangkar di baliknya.

Jangkar dipilih dari entity ber-konektivitas tertinggi di tiap kabupaten gerbang. Ini
LANDMARK di area gerbang, bukan "pusat kota" (dataset tak punya entity kota murni) —
cukup dekat untuk estimasi jarak yang bermakna.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Gateway:
    """Satu gerbang masuk. anchor_entity_id = titik hitung jarak (internal)."""
    key: str
    label: str
    kabupaten: str
    description: str
    anchor_entity_id: str
    anchor_name: str


# Jangkar terverifikasi (script konektivitas: masing-masing terhubung ke 321 tempat).
# Bila entity_id tak ada di dataset user, fallback ke resolusi runtime (lihat resolve_anchor).
GATEWAYS: tuple[Gateway, ...] = (
    Gateway(
        key="parapat", label="Parapat", kabupaten="Simalungun",
        description="Gerbang timur — terramai, dekat pelabuhan feri ke Samosir.",
        anchor_entity_id="ATTR_0001", anchor_name="Air Terjun Binanga Bolon",
    ),
    Gateway(
        key="balige", label="Balige", kabupaten="Toba",
        description="Gerbang selatan — dekat Bandara Silangit, kawasan budaya Batak.",
        anchor_entity_id="", anchor_name="Air Terjun Sampuran",
    ),
    Gateway(
        key="pangururan", label="Pangururan", kabupaten="Samosir",
        description="Gerbang Pulau Samosir — langsung ke jantung pulau.",
        anchor_entity_id="", anchor_name="Aek Rangat Pangururan",
    ),
    Gateway(
        key="tarutung", label="Tarutung", kabupaten="Tapanuli Utara",
        description="Gerbang barat — dari arah Sibolga / pantai barat.",
        anchor_entity_id="", anchor_name="Boli Boli Hot Spring",
    ),
)

DEFAULT_GATEWAY_KEY: str = "parapat"


def get_gateway(key: str) -> Gateway:
    """Ambil gateway by key; fallback ke default bila tak dikenal."""
    for g in GATEWAYS:
        if g.key == key:
            return g
    return get_gateway(DEFAULT_GATEWAY_KEY)


def resolve_anchor(gateway: Gateway, profile, matrix) -> str | None:
    """Tentukan entity_id jangkar gerbang, dgn verifikasi ke data nyata.

    Prioritas: (1) anchor_entity_id bila ada & valid di profile; (2) cari entity
    ber-konektivitas tertinggi di kabupaten gerbang. Kembalikan entity_id atau None.
    """
    ids = set(profile["entity_id"]) if profile is not None and len(profile) else set()
    if gateway.anchor_entity_id and gateway.anchor_entity_id in ids:
        return gateway.anchor_entity_id

    if profile is None or len(profile) == 0:
        return None
    # entity attraction di kabupaten gerbang dgn konektivitas tertinggi
    cand = profile[(profile["kabupaten"] == gateway.kabupaten)
                   & (profile["entity_type"] == "attraction")]
    if len(cand) == 0:
        cand = profile[profile["kabupaten"] == gateway.kabupaten]
    if len(cand) == 0:
        return None
    if matrix is not None and len(matrix):
        reach = matrix[matrix["mode"] != "unreachable"]
        conn = reach.groupby("from_entity_id").size()
        cand = cand.assign(_conn=cand["entity_id"].map(conn).fillna(0))
        return cand.sort_values("_conn", ascending=False).iloc[0]["entity_id"]
    return cand.iloc[0]["entity_id"]
