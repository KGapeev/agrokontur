"""В дереве исходников нет адреса публичного Nominatim и нет закрытого ключа."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".venv", "__pycache__", ".pytest_cache", "data"}
NEEDLE = "nominatim." + "openstreetmap.org"
SECRET = "BEGIN " + "PRIVATE KEY"


def test_repository_has_no_public_geocoder_and_no_private_key():
    offenders = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP for part in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".md", ".html", ".css", ".js", ".txt", ".toml"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if NEEDLE in text or SECRET in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
