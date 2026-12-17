"""Periode MPS dan angka MPS per plant, otomatis.

Aturan periode (dari Dede):
- Periode MPS bulan M = tanggal 26 bulan M-1 s/d tanggal 25 bulan M.
  Contoh: MPS Desember 2026 = 26 Nov 2026 s/d 25 Des 2026.
- Periode aktif = periode yang memuat tanggal KEMARIN (produksi hari ini belum lengkap).
  Jadi pada tanggal 26 dashboard masih menampilkan hasil akhir periode lama,
  dan mulai tanggal 27 pindah ke periode baru.

Sumber angka MPS:
- Sheet "INPUT MPS ODOO OTOMATIS" (total kolom J/L/M = EVA1/EVA3/EVA4), lewat tab MPS_INPUT
  di KPI_SOURCE. Sheet itu SUDAH diisi MPS bulan berikutnya sebelum periode berjalan selesai
  (input MPS bulan depan dilakukan sekitar tanggal 15). Karena itu angkanya tidak bisa dibaca
  langsung sebagai MPS periode berjalan.
- Solusi: setiap kali data diambil, angka di sheet dicatat ke "bulan MPS" yang sedang diisi di
  sheet (lihat bulan_mps_di_sheet). Hasil catatan disimpan di file JSON (volume Railway), jadi
  angka periode berjalan tetap tersimpan walau sheet sudah berisi bulan depan.
- Tab MPS_OVERRIDE di KPI_SOURCE (opsional) bisa dipakai untuk memaksa angka MPS suatu bulan.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date, timedelta

# Tanggal mulai sheet INPUT MPS dianggap sudah berisi MPS bulan berikutnya.
HARI_GANTI_INPUT = int(os.environ.get("MPS_SWITCH_DAY", "15"))
FILE_SNAPSHOT = os.environ.get("MPS_STORE_PATH", "/data/mps_snapshot.json")
FILE_SEED = os.path.join(os.path.dirname(__file__), "mps_seed.json")
PLANTS = ("EVA1", "EVA3", "EVA4")

_lock = threading.Lock()


def _tambah_bulan(tahun: int, bulan: int, n: int) -> tuple[int, int]:
    total = tahun * 12 + (bulan - 1) + n
    return total // 12, total % 12 + 1


def label(tahun: int, bulan: int) -> str:
    return f"{tahun:04d}-{bulan:02d}"


def periode_bulan(lbl: str) -> tuple[date, date]:
    """'2026-12' -> (26 Nov 2026, 25 Des 2026)."""
    th, bl = (int(x) for x in lbl.split("-"))
    pth, pbl = _tambah_bulan(th, bl, -1)
    return date(pth, pbl, 26), date(th, bl, 25)


def bulan_mps_untuk(tgl: date) -> str:
    """Bulan MPS yang periodenya memuat tanggal tgl."""
    if tgl.day >= 26:
        return label(*_tambah_bulan(tgl.year, tgl.month, 1))
    return label(tgl.year, tgl.month)


def periode_aktif(hari_ini: date) -> tuple[str, date, date]:
    lbl = bulan_mps_untuk(hari_ini - timedelta(days=1))
    mulai, akhir = periode_bulan(lbl)
    return lbl, mulai, akhir


def bulan_mps_di_sheet(hari_ini: date) -> str:
    """Bulan MPS yang diasumsikan sedang terisi di sheet INPUT MPS pada hari_ini.
    Mulai tanggal HARI_GANTI_INPUT sheet sudah berisi bulan berikutnya."""
    aktif = bulan_mps_untuk(hari_ini)
    th, bl = (int(x) for x in aktif.split("-"))
    if HARI_GANTI_INPUT <= hari_ini.day < 26:
        return label(*_tambah_bulan(th, bl, 1))
    return aktif


def _baca_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def muat_snapshot() -> dict:
    data = _baca_json(FILE_SEED)
    data.update(_baca_json(FILE_SNAPSHOT))
    return data


def simpan_snapshot(data: dict) -> bool:
    try:
        os.makedirs(os.path.dirname(FILE_SNAPSHOT) or ".", exist_ok=True)
        tmp = FILE_SNAPSHOT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, FILE_SNAPSHOT)
        return True
    except OSError:
        return False


def catat_dari_sheet(nilai_sheet: dict[str, float | None], hari_ini: date) -> tuple[str, bool]:
    """Catat total MPS dari sheet ke bulan yang sedang diisi di sheet. Kembalikan (bulan, tersimpan)."""
    lbl = bulan_mps_di_sheet(hari_ini)
    lengkap = {p: nilai_sheet.get(p) for p in PLANTS}
    if any(v is None for v in lengkap.values()):
        return lbl, False
    with _lock:
        data = muat_snapshot()
        lama = data.get(lbl, {})
        baru = {**{p: lengkap[p] for p in PLANTS}, "dicatat": hari_ini.isoformat()}
        if {p: lama.get(p) for p in PLANTS} != {p: baru[p] for p in PLANTS}:
            data[lbl] = baru
            return lbl, simpan_snapshot(data)
    return lbl, True


def mps_periode(lbl: str, override: dict[str, dict[str, float]] | None = None) -> tuple[dict[str, float] | None, str]:
    """Angka MPS per plant untuk bulan lbl + keterangan sumbernya."""
    if override and lbl in override and all(override[lbl].get(p) is not None for p in PLANTS):
        return {p: override[lbl][p] for p in PLANTS}, "MPS_OVERRIDE (manual)"
    data = muat_snapshot()
    if lbl in data:
        rec = data[lbl]
        return {p: rec[p] for p in PLANTS}, f"INPUT MPS ODOO OTOMATIS, dicatat {rec.get('dicatat', '-')}"
    return None, ""
