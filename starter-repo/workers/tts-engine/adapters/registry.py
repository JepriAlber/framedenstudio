import os
from typing import Dict

from .base_tts import BaseTTSAdapter
from .mock_tts import MockTTSAdapter

_CACHE: Dict[str, BaseTTSAdapter] = {}


def _build(engine_type: str) -> BaseTTSAdapter:
    backend = os.getenv("TTS_BACKEND", "mock").lower()
    if backend == "mock":
        return MockTTSAdapter()
    if backend == "real":
        if engine_type == "gpt_sovits":
            from .gpt_sovits import GPTSoVITSAdapter  # impor malas: httpx hanya dibutuhkan mode real

            return GPTSoVITSAdapter()
        if engine_type == "voxcpm":
            if os.getenv("VOXCPM_REMOTE_URL"):  # model di mesin GPU lain (voxcpm_server.py)
                from .voxcpm_remote import VoxCPMRemoteAdapter

                return VoxCPMRemoteAdapter()
            from .voxcpm import VoxCPMAdapter  # impor malas: torch/voxcpm hanya dimuat bila dipakai

            return VoxCPMAdapter()
        raise NotImplementedError(f"Engine {engine_type!r} belum diimplementasikan (gpt_sovits, voxcpm).")
    raise ValueError(f"TTS_BACKEND tidak dikenal: {backend!r} (gunakan 'mock' atau 'real')")


def get_adapter(engine_type: str) -> BaseTTSAdapter:
    """Satu adapter per engine_type, dibuat sekali lalu di-cache (model tetap hangat)."""
    adapter = _CACHE.get(engine_type)
    if adapter is None:
        adapter = _build(engine_type)
        adapter.load_model()
        _CACHE[engine_type] = adapter
    return adapter


def clear_cache() -> None:
    _CACHE.clear()
