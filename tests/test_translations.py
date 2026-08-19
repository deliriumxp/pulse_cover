"""Keeps translations/*.json structurally in sync with strings.json (the English source):
every key path that exists in one must exist in the other. A drift here doesn't fail loudly
in Home Assistant — a missing key just silently falls back to showing the raw key name in
that language's UI, so nothing else would catch it. No `homeassistant` package needed, pure
stdlib — always run this one.

Run:  python3 tests/test_translations.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPONENT_DIR = HERE.parent / "custom_components" / "pulse_cover"


def _key_paths(d, prefix="") -> set[str]:
    out: set[str] = set()
    if isinstance(d, dict):
        for k, v in d.items():
            path = f"{prefix}.{k}" if prefix else k
            out.add(path)
            out |= _key_paths(v, path)
    return out


def test_translations_match_strings_json_key_structure() -> None:
    source = json.loads((COMPONENT_DIR / "strings.json").read_text())
    source_keys = _key_paths(source)

    translation_files = sorted((COMPONENT_DIR / "translations").glob("*.json"))
    assert translation_files, "no translations/*.json files found"

    for path in translation_files:
        translation = json.loads(path.read_text())
        translated_keys = _key_paths(translation)
        missing = source_keys - translated_keys
        extra = translated_keys - source_keys
        assert not missing, f"{path.name}: missing keys vs strings.json: {sorted(missing)}"
        assert not extra, f"{path.name}: keys not present in strings.json: {sorted(extra)}"


if __name__ == "__main__":
    test_translations_match_strings_json_key_structure()
    print("ok — test_translations_match_strings_json_key_structure")
