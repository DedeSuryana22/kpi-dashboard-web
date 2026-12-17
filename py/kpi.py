"""Hitung 3 KPI tim Supply Planning dari data spreadsheet KPI_SOURCE.

Semua fungsi di sini murni (tidak mengambil data sendiri), jadi mudah dites.
Input tiap fungsi = list of list (baris mentah dari spreadsheet, tanpa header).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

TARGET_MPS = 0.90
TARGET_AVB = 0.75
TARGET_DOI = 0.85


# ---------- helper ----------
def to_num(v) -> float | None:
    """Ubah isi sel jadi angka. Tahan format '1.234', '1,234', '57,14%', '-463'."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "").replace(" ", "")
    if not s or s in {"-", "#N/A", "#REF!"}:
        return None
    # Kalau ada titik dan koma, anggap format Indonesia 1.234,5
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):  # 629.526 (ribuan pakai titik)
        return float(s.replace(".", ""))
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        # 1,234 (ribuan) vs 57,14 (desimal): koma diikuti 3 digit di akhir = ribuan
        s = s.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+", s) else s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def to_date(v) -> date | None:
    """Terima 2026-11-22, 11/22/2026, 22/11/2026, atau serial number Google Sheets."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(v))
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def hari_kerja(a: date, b: date) -> int:
    """Jumlah hari Senin–Sabtu dari a s/d b (inklusif)."""
    n, d = 0, a
    while d <= b:
        if d.weekday() != 6:  # 6 = Minggu
            n += 1
        d += timedelta(days=1)
    return n


# ---------- KPI 1: Capaian MPS akhir periode ----------
def hitung_mps(plant_rows: list[list], harian_rows: list[list], hari_ini: date | None = None) -> dict:
    """plant_rows: [Plant, MPS, Realisasi (opsional), Periode Mulai, Periode Akhir]
    harian_rows: [Plant, Tanggal, Produksi]  (dari RAW LHP)

    Aturan:
    - Cutoff = tanggal terakhir yang ada produksinya, maksimal kemarin (produksi hari ini
      belum lengkap, jadi belum dihitung) dan tidak melewati akhir periode.
    - Realisasi = total produksi plant dari awal periode s/d cutoff.
    - Rata-rata harian = produksi 7 hari terakhir (cutoff-6 s/d cutoff) / hari kerja di rentang itu,
      termasuk hari sebelum awal periode kalau periode baru berjalan kurang dari 7 hari.
    - Sisa hari kerja = hari kerja (Senin-Sabtu) dari cutoff+1 s/d akhir periode.
    """
    if hari_ini is None:
        hari_ini = (datetime.utcnow() + timedelta(hours=7)).date()  # WIB

    plants = []
    for r in plant_rows:
        if len(r) < 2 or not r[0]:
            continue
        r = list(r) + [None] * (5 - len(r))
        mulai, akhir = to_date(r[3]), to_date(r[4])
        if mulai is None or akhir is None:
            raise ValueError(f"Periode Mulai/Akhir untuk {r[0]} kosong atau tidak terbaca di MPS_PLANT.")
        plants.append((str(r[0]).strip(), to_num(r[1]) or 0.0, to_num(r[2]), mulai, akhir))
    if not plants:
        raise ValueError("Tab MPS_PLANT kosong.")
    mulai = min(p[3] for p in plants)
    akhir = max(p[4] for p in plants)

    batas = min(akhir, hari_ini - timedelta(days=1))
    semua = []  # semua produksi s/d batas, termasuk sebelum periode (untuk rata-rata harian)
    for r in harian_rows:
        if len(r) < 3:
            continue
        tgl, qty = to_date(r[1]), to_num(r[2])
        if r[0] and tgl and qty is not None and tgl <= batas:
            semua.append((str(r[0]).strip(), tgl, qty))
    harian = [x for x in semua if x[1] >= mulai]  # hanya dalam periode (untuk realisasi)
    if not harian:
        raise ValueError("Tidak ada data produksi harian dalam periode (cek tab MPS_HARIAN / izin IMPORTRANGE).")

    cutoff = max(t for _, t, _ in harian)
    awal7 = cutoff - timedelta(days=6)
    hk7 = max(1, hari_kerja(awal7, cutoff))
    sisa = hari_kerja(cutoff + timedelta(days=1), akhir) if akhir > cutoff else 0

    rows, tot = [], {"mps": 0.0, "realisasi": 0.0, "rata_harian": 0.0, "estimasi": 0.0}
    for plant, mps, real_manual, _, _ in plants:
        prod = [(t, q) for p, t, q in harian if p == plant]
        real = sum(q for _, q in prod) if prod else (real_manual or 0.0)
        # Rata-rata harian pakai 7 hari terakhir walau sebagian jatuh sebelum awal periode,
        # supaya di awal periode laju produksi tidak dibagi hari kerja yang datanya tidak dihitung.
        rata = sum(q for p, t, q in semua if p == plant and awal7 <= t <= cutoff) / hk7
        est = real + rata * sisa
        rows.append({
            "plant": plant, "mps": mps, "realisasi": real, "rata_harian": rata,
            "sisa_hari": sisa, "estimasi": est, "persen": est / mps if mps else None,
        })
        tot["mps"] += mps; tot["realisasi"] += real; tot["rata_harian"] += rata; tot["estimasi"] += est

    total = {"plant": "Total", **tot, "sisa_hari": sisa,
             "persen": tot["estimasi"] / tot["mps"] if tot["mps"] else None}

    # Seri harian untuk grafik: semua tanggal dalam periode, produksi per plant s/d cutoff
    tanggal, d = [], mulai
    while d <= akhir:
        tanggal.append(d)
        d += timedelta(days=1)
    per_plant = {}
    for plant, *_ in plants:
        prod = {t: q for p, t, q in harian if p == plant}
        per_plant[plant] = [prod.get(t, 0.0) if t <= cutoff else None for t in tanggal]
    seri = {
        "tanggal": [t.isoformat() for t in tanggal],
        "hari_kerja": [t.weekday() != 6 for t in tanggal],
        "per_plant": per_plant,
    }

    return {
        "seri": seri,
        "rows": rows + [total],
        "aktual": total["persen"],
        "cutoff": cutoff.isoformat(),
        "window": [awal7.isoformat(), cutoff.isoformat()],
        "hari_kerja_7": hk7,
        "periode": [mulai.isoformat(), akhir.isoformat()],
    }


# ---------- KPI 2: AVB overall ----------
_AVB_OK = re.compile(r"^DOI\s*(2\s*-\s*6|>\s*6)$", re.I)


def hitung_avb(avb_rows: list[list]) -> dict:
    """avb_rows: [Kategori, AVS HO, SKU HO, AVS KRA, SKU KRA, OVERALL SKU]"""
    data = []
    for r in avb_rows:
        if not r or not str(r[0]).strip():
            continue
        r = list(r) + [None] * (6 - len(r))
        data.append({"kategori": str(r[0]).strip(), "sku_ho": to_num(r[2]),
                     "sku_kra": to_num(r[4]), "overall_sku": to_num(r[5])})
    total = next((d for d in data if d["kategori"].lower() == "total"), None)
    if total is None:
        raise ValueError("Baris 'Total' tidak ditemukan di tab AVB (cek IMPORTRANGE sudah diizinkan).")

    def seg(nama, kol):
        ok = sum(d[kol] or 0 for d in data if _AVB_OK.match(re.sub(r"\s+", " ", d["kategori"])))
        t = total[kol] or 0
        return {"segmen": nama, "sku_ok": ok, "sku_total": t, "persen": ok / t if t else None}

    segmen = [seg("HO", "sku_ho"), seg("KRA", "sku_kra"), seg("Overall", "overall_sku")]
    return {"rows": segmen, "kategori": data, "aktual": segmen[2]["persen"]}


# ---------- KPI 3: AVB DOI SM lokal + import ----------
def hitung_doi(doi_rows: list[list]) -> dict:
    """doi_rows: 3 baris. Kolom 0-5 lokal (DOI, Ket, EVA1, EVA3, EVA4, All),
    kolom 7-12 import (struktur sama). Baris pertama = Risk of Out of Stock."""
    detail = []
    for jenis, o in (("Lokal", 0), ("Import", 7)):
        for i, r in enumerate(doi_rows[:3]):
            r = list(r) + [None] * (13 - len(r))
            if not r[o]:
                continue
            detail.append({"jenis": jenis, "kategori": str(r[o]).strip(), "urutan": i,
                           "keterangan": str(r[o + 1] or "").strip(),
                           "eva1": to_num(r[o + 2]), "eva3": to_num(r[o + 3]),
                           "eva4": to_num(r[o + 4]), "all_plant": to_num(r[o + 5])})
    if not detail:
        raise ValueError("Tab DOI kosong (cek IMPORTRANGE sudah diizinkan).")

    def seg(jenis):
        d = [x for x in detail if x["jenis"] == jenis]
        t = sum(x["all_plant"] or 0 for x in d)
        ok = sum(x["all_plant"] or 0 for x in d if x["urutan"] > 0)
        return {"jenis": jenis, "item_ok": ok, "item_total": t, "persen": ok / t if t else None}

    l, i = seg("Lokal"), seg("Import")
    T, O = l["item_total"] + i["item_total"], l["item_ok"] + i["item_ok"]
    overall = {"jenis": "Overall", "item_ok": O, "item_total": T, "persen": O / T if T else None}
    return {"rows": [l, i, overall], "detail": detail, "aktual": overall["persen"],
            "aktual_lokal": l["persen"], "aktual_import": i["persen"]}


def ringkas(aktual: float | None, target: float) -> dict:
    return {"aktual": aktual, "target": target,
            "gap": None if aktual is None else aktual - target,
            "tercapai": None if aktual is None else aktual >= target}


# ---------- KPI 5: Capaian PD CLC (minggu berjalan) ----------
TARGET_PD = 0.90
TARGET_PO = 0.90
_BULAN_ID = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7,
             "agu": 8, "ags": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12}


def parse_periode_minggu(teks: str) -> tuple[date, date] | None:
    """'30 Nov s/d 7 Des 2026' -> (2026-11-30, 2026-12-07). Tahun awal = tahun akhir,
    mundur satu tahun kalau bulan awal > bulan akhir (mis. '29 Des s/d 4 Jan 2027')."""
    m = re.match(r"\s*(\d{1,2})\s+([A-Za-z]{3})\w*\s*(\d{4})?\s*s/?d\s*(\d{1,2})\s+([A-Za-z]{3})\w*\s+(\d{4})",
                 str(teks or ""), re.I)
    if not m:
        return None
    d1, b1, y1, d2, b2, y2 = m.groups()
    b1, b2 = _BULAN_ID.get(b1.lower()), _BULAN_ID.get(b2.lower())
    if not b1 or not b2:
        return None
    y2 = int(y2)
    y1 = int(y1) if y1 else (y2 - 1 if b1 > b2 else y2)
    return date(y1, b1, int(d1)), date(y2, b2, int(d2))


def hitung_pd(pd_rows: list[list], hari_ini: date, item_rows: list[list] | None = None) -> dict:
    """pd_rows: [Minggu, PD, Receive, Capaian %, Periode] (tabel mingguan sheet DASHBOARD PD CLC),
    dipakai untuk daftar minggu dan periodenya.
    item_rows: [Type, PD W1..W4, Receive W1..W4] (sheet RECEIVE ITEM). Kalau ada, receive per minggu
    dihitung HANYA dari artikel yang punya PD di minggu itu, dibatasi maksimal PD-nya per artikel
    (definisi yang dipilih Dede, sama dengan ringkasan A8:D8 di DASHBOARD saat filter ALL).
    KPI = capaian minggu yang periodenya memuat hari ini."""
    minggu = []
    for r in pd_rows:
        r = list(r) + [None] * (5 - len(r))
        if not r[0] or not str(r[0]).strip().upper().startswith("W"):
            continue
        per = parse_periode_minggu(r[4])
        pd, rec = to_num(r[1]) or 0.0, to_num(r[2]) or 0.0
        minggu.append({"minggu": str(r[0]).strip().upper(), "pd": pd, "receive": rec,
                       "selisih": max(pd - rec, 0.0), "persen": rec / pd if pd else None,
                       "mulai": per[0].isoformat() if per else None, "akhir": per[1].isoformat() if per else None,
                       "periode_teks": str(r[4] or "").strip()})
    if not minggu:
        raise ValueError("Tabel capaian PD CLC kosong (cek tab PD_CLC / izin IMPORTRANGE).")
    artikel = {}
    if item_rows:
        for i, m in enumerate(minggu[:4]):
            pd_tot = rec_tot = rec_semua = 0.0
            daftar = []
            for r in item_rows:
                r = list(r) + [None] * (9 - len(r))
                tipe = str(r[0] or "").strip()
                if not tipe:
                    continue
                pd_a, rec_a = to_num(r[1 + i]) or 0.0, to_num(r[5 + i]) or 0.0
                rec_semua += rec_a
                if pd_a > 0:
                    pd_tot += pd_a
                    rec_tot += min(rec_a, pd_a)
                    daftar.append({"type": tipe, "pd": pd_a, "receive": min(rec_a, pd_a),
                                   "sisa": max(pd_a - rec_a, 0.0), "persen": min(rec_a, pd_a) / pd_a})
            m["receive_semua"] = rec_semua  # semua barang masuk minggu itu (angka tabel mingguan sheet)
            if pd_tot:
                m["pd"], m["receive"] = pd_tot, rec_tot
                m["selisih"], m["persen"] = max(pd_tot - rec_tot, 0.0), rec_tot / pd_tot
            artikel[m["minggu"]] = sorted(daftar, key=lambda x: (-x["sisa"], x["type"]))
    ada = [m for m in minggu if m["mulai"]]
    aktif = next((m for m in ada if m["mulai"] <= hari_ini.isoformat() <= m["akhir"]), None)
    status = "berjalan"
    if aktif is None and ada:
        if hari_ini.isoformat() < ada[0]["mulai"]:
            aktif, status = ada[0], "belum mulai"
        else:
            aktif, status = ada[-1], "selesai"
    aktif = aktif or minggu[0]
    for m in minggu:
        m["aktif"] = m is aktif
        if not m["mulai"]:
            m["status"] = "-"
        elif hari_ini.isoformat() < m["mulai"]:
            m["status"] = "belum mulai"
        elif hari_ini.isoformat() > m["akhir"]:
            m["status"] = "selesai"
        else:
            m["status"] = "berjalan"
    hari = None
    if aktif["mulai"]:
        a, b = date.fromisoformat(aktif["mulai"]), date.fromisoformat(aktif["akhir"])
        hari = {"ke": max(0, min((hari_ini - a).days + 1, (b - a).days + 1)), "dari": (b - a).days + 1}
    return {"rows": minggu, "aktif": aktif["minggu"], "status": status, "hari": hari, "aktual": aktif["persen"],
            "artikel_aktif": artikel.get(aktif["minggu"], []), "per_artikel": bool(item_rows)}


# ---------- KPI 6: Pemenuhan PO CLC ----------
def baca_agregasi(rows: list[list] | None) -> dict[str, tuple]:
    """rows: [Tipe, SO Weekly (DUS), DOI (Week)] dari LIVE AGREGASI (plant CLC). Kunci = tipe (huruf besar, tanpa spasi tepi).
    Kalau tipe muncul dua kali, baris pertama yang dipakai."""
    hasil: dict[str, tuple] = {}
    for r in rows or []:
        r = list(r) + [None] * (3 - len(r))
        kunci = str(r[0] or "").strip().upper()
        if kunci and kunci not in hasil:
            hasil[kunci] = (to_num(r[1]), to_num(r[2]))
    return hasil


def hitung_po(po_rows: list[list], header: list | None = None, agregasi_rows: list[list] | None = None) -> dict:
    """po_rows: [Type, Qty PO, Total Receive, %] (sheet RECEIVE PERSEN). KPI = total receive / total PO.
    agregasi_rows (opsional): SO weekly & DOI per type dari LIVE AGREGASI, hanya untuk informasi di tabel."""
    agr = baca_agregasi(agregasi_rows)
    items = []
    for r in po_rows:
        r = list(r) + [None] * (4 - len(r))
        tipe = str(r[0] or "").strip()
        po = to_num(r[1])
        if not tipe or po is None:
            continue
        rec = to_num(r[2]) or 0.0
        so, doi = agr.get(tipe.upper(), (None, None))
        items.append({"type": tipe, "po": po, "receive": rec, "sisa": max(po - rec, 0.0),
                      "persen": rec / po if po else None, "so_weekly": so, "doi": doi})
    tot_po = sum(i["po"] for i in items)
    tot_rec = sum(i["receive"] for i in items)
    if not items or not tot_po:
        raise ValueError("Data PO CLC kosong (cek tab PO_CLC / izin IMPORTRANGE).")
    label = str((header or [None, None])[1] or "Qty PO").strip()
    return {"items": items, "label_po": label, "total_po": tot_po, "total_receive": tot_rec,
            "sisa": max(tot_po - tot_rec, 0.0), "aktual": tot_rec / tot_po,
            "jumlah_type": sum(1 for i in items if i["po"] > 0),
            "ada_agregasi": bool(agr),
            "type_lunas": sum(1 for i in items if i["po"] > 0 and i["receive"] >= i["po"])}


# ---------- KPI 7: Simulasi closing MPS Tali ----------
TARGET_TALI = 0.90
LAG_TALI = 3      # data RPS dianggap lengkap s/d hari ini - 3
JENDELA_TALI = 6  # rata-rata dari 6 hari terakhir s/d cutoff


def bulan_dari_label(teks: str) -> str | None:
    """"MPS PERIOD '12/2026'" -> '2026-12'."""
    m = re.search(r"(\d{1,2})\s*/\s*(\d{4})", str(teks or ""))
    return f"{int(m.group(2)):04d}-{int(m.group(1)):02d}" if m else None


def hitung_mps_tali(mps_rows: list[list], harian_rows: list[list], mulai: date, akhir: date,
                    hari_ini: date, alias: dict[str, str] | None = None) -> dict:
    """mps_rows: [Product Code, Plant Tali, Plant Sandal, RPS sheet, MPS] (MONTHLY_MONITORING_TALI_RPS)
    harian_rows: [Plant, Tanggal, Product Code, Produksi] (RAW_RPS_TALI, dijumlah per hari)

    Aturan (dari Dede):
    - Cutoff = hari ini - 3 (data RPS beberapa hari terakhir belum lengkap), tidak melewati akhir periode.
    - Realisasi = RPS item yang ada di MPS (product code + plant tali) dari awal periode s/d cutoff.
    - Rata-rata harian = produksi item MPS 6 hari kalender terakhir s/d cutoff / 6
      (plant tali juga produksi di hari Minggu, jadi pakai hari kalender).
    - Estimasi akhir = realisasi + rata-rata harian x sisa hari kalender (cutoff+1 s/d akhir periode).
    """
    items, mps_plant, rps_sheet = set(), {}, {}
    for r in mps_rows:
        r = list(r) + [None] * (5 - len(r))
        kode, plant = str(r[0] or "").strip(), str(r[1] or "").strip()
        mps = to_num(r[4]) or 0.0
        if not kode or not plant or mps <= 0:
            continue
        items.add((kode, plant))
        mps_plant[plant] = mps_plant.get(plant, 0.0) + mps
        rps_sheet[plant] = rps_sheet.get(plant, 0.0) + (to_num(r[3]) or 0.0)
    if not items:
        raise ValueError("Daftar MPS Tali kosong (cek tab TALI_MPS / izin IMPORTRANGE).")

    cutoff = min(akhir, hari_ini - timedelta(days=LAG_TALI))
    awal = cutoff - timedelta(days=JENDELA_TALI - 1)
    prod = {}  # (plant, tanggal) -> qty item MPS
    data_terakhir = None
    for r in harian_rows:
        r = list(r) + [None] * (4 - len(r))
        plant, tgl, kode, qty = str(r[0] or "").strip(), to_date(r[1]), str(r[2] or "").strip(), to_num(r[3])
        kode = (alias or {}).get(kode, kode)
        if not tgl or qty is None or (kode, plant) not in items:
            continue
        data_terakhir = max(data_terakhir or tgl, tgl)
        prod[(plant, tgl)] = prod.get((plant, tgl), 0.0) + qty
    if not prod:
        raise ValueError("Data produksi tali (RAW_RPS_TALI) kosong atau belum dimuat.")

    sisa = max((akhir - cutoff).days, 0)
    plants = sorted(mps_plant)
    rows, tot = [], {"mps": 0.0, "realisasi": 0.0, "rata_harian": 0.0, "estimasi": 0.0, "rps_sheet": 0.0}
    for p in plants:
        real = sum(q for (pl, t), q in prod.items() if pl == p and mulai <= t <= cutoff)
        rata = sum(q for (pl, t), q in prod.items() if pl == p and awal <= t <= cutoff) / JENDELA_TALI
        est = real + rata * sisa
        rows.append({"plant": p, "mps": mps_plant[p], "realisasi": real, "rata_harian": rata, "sisa_hari": sisa,
                     "estimasi": est, "persen": est / mps_plant[p] if mps_plant[p] else None,
                     "rps_sheet": rps_sheet.get(p, 0.0)})
        for k in ("mps", "realisasi", "rata_harian", "estimasi"):
            tot[k] += rows[-1][k]
        tot["rps_sheet"] += rps_sheet.get(p, 0.0)
    total = {"plant": "Total", **tot, "sisa_hari": sisa, "persen": tot["estimasi"] / tot["mps"] if tot["mps"] else None}

    tanggal, d = [], mulai
    while d <= akhir:
        tanggal.append(d)
        d += timedelta(days=1)
    seri = {"tanggal": [t.isoformat() for t in tanggal], "hari_kerja": [True] * len(tanggal),
            "per_plant": {p: [prod.get((p, t), 0.0) if t <= cutoff else None for t in tanggal] for p in plants}}
    return {"rows": rows + [total], "aktual": total["persen"], "cutoff": cutoff.isoformat(),
            "window": [awal.isoformat(), cutoff.isoformat()], "hari_jendela": JENDELA_TALI,
            "periode": [mulai.isoformat(), akhir.isoformat()], "data_terakhir": data_terakhir.isoformat() if data_terakhir else None,
            "jumlah_item": len(items), "seri": seri}


# ---------- KPI 8: Estimasi capaian MPS Label ----------
TARGET_LABEL = 0.90


def siapkan_label(label_rows: list[list]) -> tuple[list[list], dict[str, str]]:
    """MONITORING_MPS_LABEL (Kode Produk, Kode Item, Deskripsi, Plant, MPS, RPS, RPS Nett, %, HP, ...)
    -> baris format MPS Tali [kode item, plant, '', HP sheet, MPS] + alias kode produk -> kode item
    (hanya kalau satu kode produk = satu kode item, supaya produksi tidak terhitung ganda)."""
    rows, per_produk = [], {}
    for r in label_rows:
        r = list(r) + [None] * (11 - len(r))
        produk, item, plant, mps = str(r[0] or "").strip(), str(r[1] or "").strip(), str(r[3] or "").strip(), to_num(r[4])
        if not item or not plant or not mps or mps <= 0:
            continue
        rows.append([item, plant, "", r[8], mps])
        per_produk.setdefault(produk, set()).add(item)
    alias = {p: next(iter(i)) for p, i in per_produk.items() if p and len(i) == 1 and p not in next(iter(i))}
    return rows, alias


def hitung_mps_label(label_rows: list[list], harian_rows: list[list], mulai: date, akhir: date, hari_ini: date) -> dict:
    """Aturan sama persis dengan MPS Tali: cutoff = hari ini - 3, rata-rata 6 hari kalender s/d cutoff,
    estimasi = realisasi s/d cutoff + rata-rata x sisa hari s/d akhir periode.
    Produksi harian dari #33 DATA_FROM_PRODUKSI plant PVC1/PVC4, kode berawalan PS, hanya item yang ada di MPS Label."""
    rows, alias = siapkan_label(label_rows)
    if not rows:
        raise ValueError("Daftar MPS Label kosong (cek tab LABEL_MPS / izin IMPORTRANGE).")
    # Hanya kode produk berawalan "PS" (label) yang dihitung ke realisasi dan rata-rata.
    harian_rows = [r for r in harian_rows if len(r) > 2 and str(r[2]).strip().upper().startswith("PS")]
    try:
        hasil = hitung_mps_tali(rows, harian_rows, mulai, akhir, hari_ini, alias)
    except ValueError as e:
        raise ValueError(str(e).replace("tali (RAW_RPS_TALI)", "label (#33 DATA_FROM_PRODUKSI PVC1/PVC4)")
                         .replace("MPS Tali", "MPS Label").replace("TALI_MPS", "LABEL_MPS")) from None
    for r in hasil["rows"]:
        r["hp_sheet"] = r.pop("rps_sheet", 0.0)
    return hasil


# ---------- KPI 9: Okupansi gudang bulan berjalan ----------


def tgl_indo(v) -> date | None:
    """'15 Des 2026' / '15 Desember 2026' / format tanggal biasa -> date."""
    d = to_date(v)
    if d:
        return d
    m = re.fullmatch(r"\s*(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})\s*", str(v or ""))
    if not m:
        return None
    bln = _BULAN_ID.get(m.group(2)[:3].lower())
    if not bln:
        return None
    try:
        return date(int(m.group(3)), bln, int(m.group(1)))
    except ValueError:
        return None


def hitung_okupansi(rows: list[list], sekarang: datetime) -> dict:
    """rows: tab OKUPANSI = 'AKTUAL IN-OUT'!A3:L60 (#Simulasi Okupansi), baris pertama header.
    Kolom: A Tanggal, B Plan in, C Aktual in, D Selisih in, E Plan out, F Aktual out, G Selisih out,
           H Plan stok akhir, I Aktual stok akhir, J Plan okupansi, K Aktual okupansi, L Aktual out stuffing.

    Aturan (dari Dede): selalu pakai baris tanggal H-1 dari hari ini.
    Target = Plan okupansi, realisasi = Aktual okupansi. Okupansi makin rendah makin baik:
    tercapai kalau aktual <= plan. Kalau baris tanggal itu belum punya aktual, pakai tanggal terakhir yang terisi."""
    seri = []
    for r in rows or []:
        r = list(r) + [None] * (12 - len(r))
        t = tgl_indo(r[0])
        if t is None:
            continue

        def pct(v):
            x = to_num(v)
            return None if x is None else (x / 100 if abs(x) > 1.5 else x)

        seri.append({"tanggal": t.isoformat(), "plan_in": to_num(r[1]), "aktual_in": to_num(r[2]),
                     "plan_out": to_num(r[4]), "aktual_out": to_num(r[5]),
                     "plan_stok": to_num(r[7]), "aktual_stok": to_num(r[8]),
                     "plan": pct(r[9]), "aktual": pct(r[10])})
    if not seri:
        raise ValueError("Data okupansi kosong (cek tab OKUPANSI / izin IMPORTRANGE ke Simulasi Okupansi).")
    seri.sort(key=lambda x: x["tanggal"])

    pilih = sekarang.date() - timedelta(days=1)
    kandidat = [s for s in seri if s["tanggal"] <= pilih.isoformat() and s["aktual"] is not None and s["plan"] is not None]
    if not kandidat:
        raise ValueError(f"Belum ada aktual okupansi s/d {pilih.isoformat()} di sheet AKTUAL IN-OUT.")
    baris = kandidat[-1]
    bulan = baris["tanggal"][:7]  # grafik & tabel hanya bulan berjalan (bulan dari tanggal yang dipakai)
    seri = [s for s in seri if s["tanggal"][:7] == bulan]
    return {"tanggal": baris["tanggal"], "tanggal_aturan": pilih.isoformat(),
            "pakai_cadangan": baris["tanggal"] != pilih.isoformat(),
            "plan": baris["plan"], "aktual": baris["aktual"], "baris": baris, "seri": seri}


def ringkas_maks(aktual: float | None, target: float | None) -> dict:
    """Untuk KPI yang makin rendah makin baik (okupansi). gap > 0 = di bawah plan (baik)."""
    ok = aktual is not None and target is not None
    return {"aktual": aktual, "target": target, "arah": "maks",
            "gap": (target - aktual) if ok else None,
            "tercapai": (aktual <= target) if ok else None}
