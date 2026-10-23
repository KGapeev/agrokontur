"""PMTiles читается кусками: ответ Range, а не весь файл."""

import threading
import urllib.request
from pathlib import Path

from agrokontur.tileserver import serve


def test_range_returns_slice(tmp_path: Path):
    target = tmp_path / "russia.pmtiles"
    target.write_bytes(b"abcdefghijklmnopqrstuvwxyz")
    server = serve(port=0, root=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/russia.pmtiles",
        headers={"Range": "bytes=0-3"},
    )
    try:
        assert host == "127.0.0.1"
        with urllib.request.urlopen(request) as response:
            assert response.status == 206
            assert response.headers["Accept-Ranges"] == "bytes"
            assert response.headers["Content-Range"] == "bytes 0-3/26"
            assert response.read() == b"abcd"
        broken = urllib.request.Request(
            f"http://127.0.0.1:{port}/russia.pmtiles",
            headers={"Range": "bytes=abc"},
        )
        try:
            urllib.request.urlopen(broken)
            raise AssertionError("битый Range должен получить 400")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
    finally:
        server.shutdown()


def test_tileserver_refuses_other_names(tmp_path: Path):
    (tmp_path / "russia.pmtiles").write_bytes(b"tiles")
    (tmp_path / "agrokontur.sqlite").write_bytes(b"secret")
    server = serve(port=0, root=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        for name in ("agrokontur.sqlite", "sample.bin", "agrokontur.sqlite-wal"):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/{name}")
                raise AssertionError(name)
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
    finally:
        server.shutdown()
