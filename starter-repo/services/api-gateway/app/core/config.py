import os
from pathlib import Path

# Seluruh path file di database / antar-service relatif terhadap STORAGE_DIR.
STORAGE_DIR: Path = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

TARGET_LUFS: float = float(os.getenv("TARGET_LUFS", "-14.0"))

DATABASE_URL: str = os.getenv("DATABASE_URL") or f"sqlite:///{(STORAGE_DIR / 'framedenstudio.db').as_posix()}"


def resolve_storage_path(rel: str) -> Path:
    """Gabungkan dengan STORAGE_DIR; raise ValueError jika hasilnya keluar dari STORAGE_DIR."""
    candidate = (STORAGE_DIR / rel).resolve()
    if candidate != STORAGE_DIR and STORAGE_DIR not in candidate.parents:
        raise ValueError("Path berada di luar STORAGE_DIR.")
    return candidate
