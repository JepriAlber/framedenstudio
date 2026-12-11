import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional


SATUAN = ["", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan", "sepuluh", "sebelas"]


def angka_ke_kata(n: int) -> str:
    """Mengonversi bilangan bulat menjadi ejaan Bahasa Indonesia."""
    if n < 0:
        return "minus " + angka_ke_kata(abs(n))
    if n == 0:
        return "nol"
    if n < 12:
        return SATUAN[n]
    if n < 20:
        return angka_ke_kata(n - 10) + " belas"
    if n < 100:
        hasil = angka_ke_kata(n // 10) + " puluh"
        if n % 10 > 0:
            hasil += " " + angka_ke_kata(n % 10)
        return hasil
    if n < 200:
        hasil = "seratus"
        if n - 100 > 0:
            hasil += " " + angka_ke_kata(n - 100)
        return hasil
    if n < 1000:
        hasil = angka_ke_kata(n // 100) + " ratus"
        if n % 100 > 0:
            hasil += " " + angka_ke_kata(n % 100)
        return hasil
    if n < 2000:
        hasil = "seribu"
        if n - 1000 > 0:
            hasil += " " + angka_ke_kata(n - 1000)
        return hasil
    if n < 1_000_000:
        hasil = angka_ke_kata(n // 1000) + " ribu"
        if n % 1000 > 0:
            hasil += " " + angka_ke_kata(n % 1000)
        return hasil
    if n < 1_000_000_000:
        hasil = angka_ke_kata(n // 1_000_000) + " juta"
        if n % 1_000_000 > 0:
            hasil += " " + angka_ke_kata(n % 1_000_000)
        return hasil
    if n < 1_000_000_000_000:
        hasil = angka_ke_kata(n // 1_000_000_000) + " miliar"
        if n % 1_000_000_000 > 0:
            hasil += " " + angka_ke_kata(n % 1_000_000_000)
        return hasil
    return str(n)


def digit_ke_kata(digits: str) -> str:
    """Membaca digit satu per satu (untuk bagian desimal): '25' -> 'dua lima'."""
    return " ".join("nol" if d == "0" else SATUAN[int(d)] for d in digits)


# Bilangan: pemisah ribuan titik (10.000) atau bilangan polos.
_NUM = r"(?:\d{1,3}(?:\.\d{3})+|\d+)"


def _int_words(num: str) -> str:
    return angka_ke_kata(int(num.replace(".", "")))


def _number_words(int_part: str, frac_part: Optional[str] = None) -> str:
    words = _int_words(int_part)
    if frac_part:
        words += " koma " + digit_ke_kata(frac_part)
    return words


class ScriptParser:
    """
    Memecah naskah panjang menjadi blok kalimat pendek dan menormalisasi teks
    Bahasa Indonesia agar pelafalan TTS natural.
    """

    def __init__(self, lexicon_path: Optional[Path] = None):
        self.lexicon: Dict[str, str] = {}
        if lexicon_path and lexicon_path.exists():
            with open(lexicon_path, "r", encoding="utf-8") as f:
                self.lexicon = json.load(f)
        self._lexicon_pattern = self._build_lexicon_pattern()

    @staticmethod
    def _is_acronym(term: str) -> bool:
        """Akronim (semua huruf kapital, mis. AI, API, UI/UX) dicocokkan case-sensitive."""
        return term.isupper()

    def _build_lexicon_pattern(self) -> Optional[re.Pattern]:
        if not self.lexicon:
            return None
        # Kunci terpanjang dulu agar 'UI/UX' menang atas 'UI'.
        keys = sorted(self.lexicon, key=len, reverse=True)
        alternation = "|".join(re.escape(k) for k in keys)
        return re.compile(rf"(?<!\w)(?:{alternation})(?!\w)", flags=re.IGNORECASE)

    def _apply_lexicon(self, text: str) -> str:
        if self._lexicon_pattern is None:
            return text

        def replace(match: re.Match) -> str:
            found = match.group(0)
            if found in self.lexicon:  # cocok persis (case-sensitive)
                return self.lexicon[found]
            for term, phonetic in self.lexicon.items():
                # Kecocokan beda huruf hanya sah untuk kunci non-akronim.
                if not self._is_acronym(term) and term.lower() == found.lower():
                    return phonetic
            return found  # mis. kata biasa "api" tidak diubah

        # Satu kali lewat: hasil pengganti tidak diproses ulang oleh kunci lain.
        return self._lexicon_pattern.sub(replace, text)

    def normalize_text(self, text: str) -> str:
        # 1. Simbol
        text = text.replace("&", " dan ")
        text = re.sub(r"#(?=[A-Za-z])", "tagar ", text)

        # 2a. Rupiah dengan satuan desimal: Rp1,5 juta -> satu koma lima juta rupiah
        text = re.sub(
            rf"\bRp\.?\s?({_NUM}),(\d+)\s*(ribu|juta|miliar|milyar|triliun)\b",
            lambda m: f"{_number_words(m.group(1), m.group(2))} {m.group(3)} rupiah",
            text,
            flags=re.IGNORECASE,
        )

        # 2b. Rupiah: Rp150.000 / Rp 150.000 / Rp 1.500.000,-
        text = re.sub(
            rf"\bRp\.?\s?({_NUM})(?:,-)?",
            lambda m: f"{_int_words(m.group(1))} rupiah",
            text,
            flags=re.IGNORECASE,
        )

        # 3. Persentase (termasuk desimal): 45% / 12,5%
        text = re.sub(
            rf"(?<![\w.,])({_NUM})(?:,(\d+))?%",
            lambda m: f"{_number_words(m.group(1), m.group(2))} persen",
            text,
        )

        # 4. Desimal: 3,5 -> tiga koma lima
        text = re.sub(
            rf"(?<![\w.,])({_NUM}),(\d+)(?![\w])",
            lambda m: _number_words(m.group(1), m.group(2)),
            text,
        )

        # 5. Angka dengan pemisah ribuan titik (10.000)
        text = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda m: _int_words(m.group(0)), text)

        # 6. Bilangan bulat mandiri
        text = re.sub(r"\b\d+\b", lambda m: angka_ke_kata(int(m.group(0))), text)

        # 7. Kamus pelafalan kustom (Lexicon)
        text = self._apply_lexicon(text)

        # Rapikan spasi berlebih
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def compute_block_hash(
        normalized_text: str,
        voice_id: str = "default",
        speed: float = 1.0,
        seed: int = 42,
    ) -> str:
        payload = f"{normalized_text}|{voice_id}|{speed:.2f}|{seed}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def parse(
        self,
        text: str,
        sentence_pause_ms: int = 350,
        paragraph_pause_ms: int = 650,
    ) -> List[Dict]:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
        blocks: List[Dict] = []
        order_idx = 0

        for p_idx, paragraph in enumerate(paragraphs):
            # Pecah kalimat berdasarkan tanda baca akhir (. ! ?) diikuti spasi
            sentences = re.split(r"(?<=[\.!\?])\s+", paragraph)
            sentences = [s.strip() for s in sentences if s.strip()]

            for s_idx, sentence in enumerate(sentences):
                is_last_sentence_in_paragraph = s_idx == len(sentences) - 1
                is_last_paragraph = p_idx == len(paragraphs) - 1

                if is_last_paragraph and is_last_sentence_in_paragraph:
                    pause_ms = 0
                elif is_last_sentence_in_paragraph:
                    pause_ms = paragraph_pause_ms
                else:
                    pause_ms = sentence_pause_ms

                norm = self.normalize_text(sentence)
                blocks.append(
                    {
                        "order_index": order_idx,
                        "raw_text": sentence,
                        "normalized_text": norm,
                        "pause_after_ms": pause_ms,
                        "audio_hash": self.compute_block_hash(norm),
                    }
                )
                order_idx += 1

        return blocks
