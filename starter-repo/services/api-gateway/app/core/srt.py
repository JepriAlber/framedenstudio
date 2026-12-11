from typing import Dict, List


def format_timestamp(ms: int) -> str:
    """Milidetik -> 'HH:MM:SS,mmm' (format SRT)."""
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _clean_text(text: str) -> str:
    # Baris kosong mengakhiri entri SRT, jadi teks dipadatkan menjadi satu baris.
    return " ".join(text.split())


def build_srt(entries: List[Dict]) -> str:
    """
    entries: [{start_ms, end_ms, text}, ...]. Nomor mulai dari 1, satu baris kosong antar entri.
    Entri dengan end < start dibetulkan menjadi end = start.
    """
    blocks = []
    for idx, entry in enumerate(entries, start=1):
        start = int(entry["start_ms"])
        end = max(int(entry["end_ms"]), start)
        blocks.append(
            f"{idx}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{_clean_text(entry['text'])}\n"
        )
    return "\n".join(blocks)
