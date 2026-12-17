"""Titik masuk versi web (GitHub Pages). Dijalankan di browser lewat Pyodide.

JavaScript mengambil CSV tiap tab KPI_SOURCE langsung dari Google Sheets,
lalu memanggil hitung(json_teks) dengan {tab: {"csv": teks} | {"error": pesan}}.
Hasilnya JSON yang sama persis dengan /api/kpi di versi server.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

import dashboard

# Tab yang wajib ada; tab lain boleh gagal tanpa menjatuhkan KPI lain (sama dengan sumber_data.py).
WAJIB = {"AVB", "DOI", "MPS_HARIAN"}


def _raw_dari_csv(data: dict) -> dict:
    raw: dict = {}
    for tab, isi in data.items():
        if "error" in isi:
            if tab in WAJIB:
                raise RuntimeError(f"Tab {tab} tidak bisa dibaca: {isi['error']}")
            raw["_error_" + tab] = isi["error"]
            rows: list[list] = []
        else:
            rows = list(csv.reader(io.StringIO(isi["csv"])))
        raw[tab] = rows[1:] if rows else []
        raw["_header_" + tab] = rows[0] if rows else []
    return raw


def hitung(json_teks: str) -> str:
    try:
        raw = _raw_dari_csv(json.loads(json_teks))
        hasil = dashboard.hitung_dari_raw(raw, "browser")
    except Exception as e:  # noqa: BLE001
        hasil = {"error": f"Gagal membaca spreadsheet: {e}",
                 "diambil": datetime.now(dashboard.WIB).isoformat(timespec="seconds")}
    return json.dumps(hasil, default=str)
