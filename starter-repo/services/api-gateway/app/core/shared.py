from pathlib import Path

from app.core.script_parser import ScriptParser

LEXICON_PATH = Path(__file__).parent / "lexicon.json"

# Satu instance bersama (kamus dimuat sekali), dipakai semua endpoint.
script_parser = ScriptParser(lexicon_path=LEXICON_PATH)
