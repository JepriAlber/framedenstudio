from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional


class BaseTTSAdapter(ABC):
    """
    Kontrak standar untuk seluruh mesin TTS / Voice Cloning.
    Memungkinkan pergantian model (GPT-SoVITS, OpenVoice, StyleTTS2, dll.)
    tanpa mengubah kode API Gateway maupun Frontend.
    """

    @abstractmethod
    def load_model(self) -> None:
        """Memuat bobot model ke GPU/CPU."""
        raise NotImplementedError

    @abstractmethod
    def extract_speaker_embedding(self, reference_audio_path: Path, output_embedding_path: Path) -> Path:
        """Mengekstrak ciri khas warna suara dari sampel audio referensi."""
        raise NotImplementedError

    @abstractmethod
    def synthesize(
        self,
        text: str,
        reference_audio_path: Path,
        reference_text: str,
        output_wav_path: Path,
        speed: float = 1.0,
        embedding_path: Optional[Path] = None,
        seed: Optional[int] = None,
    ) -> Path:
        """
        Menghasilkan file audio WAV dari teks berdasarkan profil suara referensi.
        `seed` (opsional) membuat hasil dapat diulang; adapter yang tidak mendukungnya boleh mengabaikan.
        """
        raise NotImplementedError
