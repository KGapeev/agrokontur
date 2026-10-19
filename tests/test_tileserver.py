"""PMTiles читается кусками: ответ Range, а не весь файл."""

import threading
import urllib.request
from pathlib import Path

from agrokontur.tileserver import serve


def test_range_returns_slice(tmp_path: Path):
    target = tmp_path / "sample.bin"
    target.write_bytes(b"abcdefghijklmnopqrstuvwxyz")
    server = serve(port=0, root=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/sample.bin",
        headers={"Range": "bytes=0-3"},
    )
    try:
        with urllib.request.urlopen(request) as response:
            assert response.status == 206
            assert response.headers["Accept-Ranges"] == "bytes"
            assert response.headers["Content-Range"] == "bytes 0-3/26"
            assert response.read() == b"abcd"
    finally:
        server.shutdown()
