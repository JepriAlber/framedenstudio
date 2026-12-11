import json
from pathlib import Path

import pytest

from app.core.script_parser import ScriptParser, angka_ke_kata

LEXICON = Path(__file__).resolve().parents[1] / "app" / "core" / "lexicon.json"


@pytest.fixture(scope="module")
def parser():
    return ScriptParser(lexicon_path=LEXICON)


# ---------- angka ----------
@pytest.mark.parametrize(
    "n,expected",
    [
        (0, "nol"),
        (11, "sebelas"),
        (12, "dua belas"),
        (100, "seratus"),
        (101, "seratus satu"),
        (1000, "seribu"),
        (1999, "seribu sembilan ratus sembilan puluh sembilan"),
        (2025, "dua ribu dua puluh lima"),
        (1_000_000, "satu juta"),
    ],
)
def test_angka_ke_kata(n, expected):
    assert angka_ke_kata(n) == expected


# ---------- QA-02 ----------
def test_qa02_rupiah_dan_persen(parser):
    assert (
        parser.normalize_text("Harganya Rp250.500 atau diskon 15%.")
        == "Harganya dua ratus lima puluh ribu lima ratus rupiah atau diskon lima belas persen."
    )


def test_rupiah_dengan_spasi_dan_akhiran_koma_strip(parser):
    assert parser.normalize_text("Rp 1.500.000,-") == "satu juta lima ratus ribu rupiah"


def test_rupiah_titik_akhir_kalimat_tidak_tertelan(parser):
    assert parser.normalize_text("Harga Rp150.000.") == "Harga seratus lima puluh ribu rupiah."


def test_rupiah_desimal_dengan_satuan(parser):
    assert parser.normalize_text("Harga Rp1,5 juta") == "Harga satu koma lima juta rupiah"
    assert parser.normalize_text("Rp2,25 miliar.") == "dua koma dua lima miliar rupiah."


def test_desimal(parser):
    assert parser.normalize_text("Nilainya 3,5 saja") == "Nilainya tiga koma lima saja"
    assert parser.normalize_text("Angka 0,25") == "Angka nol koma dua lima"


def test_pemisah_ribuan_tidak_rusak(parser):
    assert parser.normalize_text("Ada 10.000 orang") == "Ada sepuluh ribu orang"


def test_persen_desimal(parser):
    assert parser.normalize_text("Naik 12,5%") == "Naik dua belas koma lima persen"


# ---------- QA-03 + kamus ----------
def test_qa03_akronim_kamus(parser):
    out = parser.normalize_text("Pakai API dan UI/UX terbaik")
    assert "e pi ai" in out
    assert "yu ai yu eks" in out
    assert "/" not in out


def test_kata_api_biasa_tidak_diubah(parser):
    assert parser.normalize_text("Api unggun menyala") == "Api unggun menyala"
    assert parser.normalize_text("api unggun menyala") == "api unggun menyala"


def test_kunci_campuran_case_insensitive(parser):
    assert parser.normalize_text("Buka youtube dulu") == "Buka yutub dulu"


def test_singkatan_huruf_kecil_umum(parser):
    assert parser.normalize_text("buku, majalah, dll") == "buku, majalah, dan lain-lain"


def test_entri_kamus_baru(parser):
    data = json.loads(LEXICON.read_text(encoding="utf-8"))
    for key in ("CTA", "SEO", "HP", "APK", "Wi-Fi", "Facebook", "Instagram"):
        assert key in data
    assert len(data) >= 30
    assert parser.normalize_text("Pakai Wi-Fi") != "Pakai Wi-Fi"


def test_kamus_tidak_diterapkan_dua_kali(parser):
    # hasil pengganti tidak boleh diproses ulang oleh kunci lain
    assert parser.normalize_text("AI") == "e ai"


# ---------- simbol ----------
def test_simbol(parser):
    assert parser.normalize_text("Nasi & lauk") == "Nasi dan lauk"
    assert parser.normalize_text("Ikuti #belajar") == "Ikuti tagar belajar"


# ---------- hash ----------
def test_hash_seed_membedakan():
    a = ScriptParser.compute_block_hash("halo", "v1", 1.0, seed=1)
    b = ScriptParser.compute_block_hash("halo", "v1", 1.0, seed=2)
    assert a != b


def test_hash_deterministik_dan_default():
    assert ScriptParser.compute_block_hash("halo") == ScriptParser.compute_block_hash("halo", "default", 1.0, 42)
    assert ScriptParser.compute_block_hash("halo", "v1", 1.0) == ScriptParser.compute_block_hash("halo", "v1", 1.0)


def test_hash_speed_dan_voice_membedakan():
    base = ScriptParser.compute_block_hash("halo", "v1", 1.0)
    assert base != ScriptParser.compute_block_hash("halo", "v1", 1.2)
    assert base != ScriptParser.compute_block_hash("halo", "v2", 1.0)


# ---------- parse ----------
def test_parse_jeda_paragraf(parser):
    blocks = parser.parse("Kalimat satu. Kalimat dua.\n\nParagraf dua di sini.")
    assert [b["pause_after_ms"] for b in blocks] == [350, 650, 0]
    assert [b["order_index"] for b in blocks] == [0, 1, 2]
    assert set(blocks[0]) == {"order_index", "raw_text", "normalized_text", "pause_after_ms", "audio_hash"}


# ---------- pengayaan parser (roadmap minggu 3-4) ----------
@pytest.mark.parametrize(
    "src,expected",
    [
        ("Tanggal 17/08/1945.", "Tanggal tujuh belas Agustus seribu sembilan ratus empat puluh lima."),
        ("Mulai jam 14.30 ya.", "Mulai jam empat belas tiga puluh ya."),
        ("Pukul 09:00 tepat.", "Pukul sembilan tepat."),
        ("Hubungi 0812-3456-7890.", "Hubungi nol delapan satu dua tiga empat lima enam tujuh delapan sembilan nol."),
        ("Harga $50 atau US$ 1.500.", "Harga lima puluh dolar atau seribu lima ratus dolar."),
        ("Urutan ke-3 dan ke-1.", "Urutan ketiga dan pertama."),
        ("Beli 3x lipat, 1/2 porsi.", "Beli tiga kali lipat, setengah porsi."),
        ("Suhu 25°C.", "Suhu dua puluh lima derajat Celsius."),
        ("Berat 3,5 kg.", "Berat tiga koma lima kilogram."),
        ("Versi 2.5 rilis.", "Versi dua koma lima rilis."),
        ("Dr. Budi dari PT. Maju.", "dokter Budi dari pe te Maju."),
    ],
)
def test_aturan_normalisasi_baru(parser, src, expected):
    assert parser.normalize_text(src) == expected


def test_angka_ribuan_tidak_jadi_desimal_titik(parser):
    assert parser.normalize_text("Ada 1.500 dan 10.000.000 orang.") == "Ada seribu lima ratus dan sepuluh juta orang."


def test_jam_tanpa_kata_jam_tidak_dianggap_waktu(parser):
    # tanpa 'jam'/'pukul' dan tanpa titik dua, 14.30 dibaca sebagai desimal
    assert parser.normalize_text("Skor 14.30.") == "Skor empat belas koma tiga nol."


def test_pecah_kalimat_tidak_terpotong_singkatan(parser):
    blocks = parser.parse("Saya Dr. Budi dari PT. Maju. Apa kabar? Bertemu A. Rahman. Sampai jumpa.")
    assert [b["raw_text"] for b in blocks] == [
        "Saya Dr. Budi dari PT. Maju.",
        "Apa kabar?",
        "Bertemu A. Rahman.",
        "Sampai jumpa.",
    ]


def test_istilah_teknologi_baru(parser):
    assert parser.normalize_text("Belajar Python dan GitHub untuk SQL.") == "Belajar paiton dan git hab untuk es ku el."
