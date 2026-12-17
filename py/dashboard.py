"""Perhitungan dashboard dari data mentah spreadsheet (tanpa Flask / requests).

Dipakai oleh app.py (server) dan web/ (dijalankan di browser lewat Pyodide).
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import kpi
import periode_mps

WIB = timezone(timedelta(hours=7))


def _bagian(fn, *args):
    """Jalankan satu perhitungan KPI. Kalau gagal, KPI lain tetap tampil."""
    try:
        return fn(*args), None
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def _override(rows: list[list]) -> dict:
    """Tab MPS_PLANT = override manual opsional: Bulan MPS (yyyy-mm) | EVA1 | EVA3 | EVA4."""
    hasil = {}
    for r in rows:
        r = list(r) + [None] * (4 - len(r))
        lbl = str(r[0] or "").strip()[:7]
        if len(lbl) == 7 and lbl[4] == "-":
            nilai = {p: kpi.to_num(v) for p, v in zip(periode_mps.PLANTS, r[1:4])}
            if all(v is not None for v in nilai.values()):
                hasil[lbl] = nilai
    return hasil


def hitung_mps_otomatis(raw: dict) -> dict:
    hari_ini = datetime.now(WIB).date()
    # 1) catat MPS yang sedang terisi di sheet INPUT MPS ke bulannya
    baris = raw.get("MPS_INPUT") or [[]]
    sheet = dict(zip(("EVA1", "EVA2", "EVA3", "EVA4"), (kpi.to_num(v) for v in (baris[0] if baris else []))))
    bulan_sheet, tersimpan = periode_mps.catat_dari_sheet(sheet, hari_ini)
    # 2) periode aktif + MPS-nya
    lbl, mulai, akhir = periode_mps.periode_aktif(hari_ini)
    mps, sumber = periode_mps.mps_periode(lbl, _override(raw.get("MPS_PLANT") or []))
    if mps is None:
        raise ValueError(f"MPS untuk periode {lbl} belum tercatat. Isi tab MPS_PLANT (Bulan MPS {lbl}) atau cek tab MPS_INPUT.")
    rows = [[p, mps[p], None, mulai.isoformat(), akhir.isoformat()] for p in periode_mps.PLANTS]
    hasil = kpi.hitung_mps(rows, raw["MPS_HARIAN"], hari_ini)
    hasil["bulan_mps"] = lbl
    hasil["sumber_mps"] = sumber
    hasil["input_sheet"] = {"bulan": bulan_sheet, "tersimpan": tersimpan}
    return hasil


def hitung_tali(raw: dict) -> dict:
    hari_ini = datetime.now(WIB).date()
    rows = raw.get("TALI_MPS") or []
    label = next((r[6] for r in rows if len(r) > 6 and str(r[6]).strip()), "")
    lbl = kpi.bulan_dari_label(label)
    if lbl:
        mulai, akhir = periode_mps.periode_bulan(lbl)
    else:
        lbl, mulai, akhir = periode_mps.periode_aktif(hari_ini)
    hasil = kpi.hitung_mps_tali(rows, raw.get("TALI_HARIAN") or [], mulai, akhir, hari_ini)
    hasil["bulan_mps"] = lbl
    return hasil


def hitung_label(raw: dict) -> dict:
    hari_ini = datetime.now(WIB).date()
    harian = raw.get("LABEL_HARIAN") or []
    label = next((r[5] for r in harian if len(r) > 5 and str(r[5]).strip()), "")
    lbl = kpi.bulan_dari_label(label)
    if lbl:
        mulai, akhir = periode_mps.periode_bulan(lbl)
    else:
        lbl, mulai, akhir = periode_mps.periode_aktif(hari_ini)
    hasil = kpi.hitung_mps_label(raw.get("LABEL_MPS") or [], harian, mulai, akhir, hari_ini)
    hasil["bulan_mps"] = lbl
    return hasil


def hitung_dari_raw(raw: dict, mode: str = "csv") -> dict:

    mps, e_mps = _bagian(hitung_mps_otomatis, raw)
    avb, e_avb = _bagian(kpi.hitung_avb, raw["AVB"])
    doi, e_doi = _bagian(kpi.hitung_doi, raw["DOI"])
    hari_ini = datetime.now(WIB).date()
    pd, e_pd = _bagian(kpi.hitung_pd, raw.get("PD_CLC") or [], hari_ini, raw.get("PD_ITEM") or None)
    po, e_po = _bagian(kpi.hitung_po, raw.get("PO_CLC") or [], raw.get("_header_PO_CLC"),
                       raw.get("PO_AGREGASI") or [])
    tali, e_tali = _bagian(hitung_tali, raw)
    label, e_label = _bagian(hitung_label, raw)
    okup, e_okup = _bagian(kpi.hitung_okupansi, raw.get("OKUPANSI") or [], datetime.now(WIB))

    return {
        "diambil": datetime.now(WIB).isoformat(timespec="seconds"),
        "mode": mode,
        "kpi": {
            "mps": {**kpi.ringkas(mps and mps["aktual"], kpi.TARGET_MPS), "error": e_mps},
            "avb": {**kpi.ringkas(avb and avb["aktual"], kpi.TARGET_AVB), "error": e_avb},
            "doi_lokal": {**kpi.ringkas(doi and doi["aktual_lokal"], kpi.TARGET_DOI), "error": e_doi},
            "doi_import": {**kpi.ringkas(doi and doi["aktual_import"], kpi.TARGET_DOI), "error": e_doi},
            "pd_clc": {**kpi.ringkas(pd and pd["aktual"], kpi.TARGET_PD), "error": e_pd},
            "po_clc": {**kpi.ringkas(po and po["aktual"], kpi.TARGET_PO), "error": e_po},
            "mps_tali": {**kpi.ringkas(tali and tali["aktual"], kpi.TARGET_TALI), "error": e_tali},
            "mps_label": {**kpi.ringkas(label and label["aktual"], kpi.TARGET_LABEL), "error": e_label},
            "okupansi": {**kpi.ringkas_maks(okup and okup["aktual"], okup and okup["plan"]), "error": e_okup},
        },
        "mps": mps, "avb": avb, "doi": doi, "pd": pd, "po": po, "tali": tali, "label": label, "okupansi": okup,
    }
