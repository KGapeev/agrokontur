"""Домен импортируется, даже если Streamlit запрещён."""

import subprocess
import sys
from pathlib import Path


def test_domain_imports_without_streamlit():
    root = Path(__file__).resolve().parents[1]
    code = """
import sys
class _Block:
    def find_spec(self, name, path, target=None):
        if name == "streamlit" or name.startswith("streamlit."):
            raise ImportError("streamlit blocked")
        return None
sys.meta_path.insert(0, _Block())
import agrokontur.domain
import agrokontur.domain.money
import agrokontur.domain.territory
print("ok")
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout
