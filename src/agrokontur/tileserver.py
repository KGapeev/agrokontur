"""Раздача PMTiles с ответом Range. MapLibre запрашивает куски файла, не весь архив."""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agrokontur.config import data_dir, tile_port


TILE_NAME = "russia.pmtiles"


def _file_for(url_path: str, root: Path) -> Path | None:
    name = url_path.split("?", 1)[0].rstrip("/").split("/")[-1]
    if name != TILE_NAME:
        return None
    candidate = (root / name).resolve()
    if root.resolve() not in candidate.parents and candidate != root.resolve():
        return None
    if candidate.is_file():
        return candidate
    return None


def make_handler(root: Path):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, method: str) -> None:
            target = _file_for(self.path, root)
            if target is None:
                self.send_error(404)
                return
            size = target.stat().st_size
            start, end = 0, size - 1
            status = 200
            header = self.headers.get("Range")
            if header and header.startswith("bytes="):
                try:
                    chunk = header.split("=", 1)[1].split(",")[0].strip()
                    left, _, right = chunk.partition("-")
                    if left:
                        start = int(left)
                    if right:
                        end = int(right)
                    elif not left and right:
                        start = max(size - int(right), 0)
                        end = size - 1
                    start = max(0, start)
                    end = min(end, size - 1)
                except ValueError:
                    self.send_error(400)
                    return
                status = 206
            length = max(0, end - start + 1)
            self.send_response(status)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(length))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers", "Accept-Ranges, Content-Range, Content-Length")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if method == "GET" and length:
                with target.open("rb") as handle:
                    handle.seek(start)
                    remaining = length
                    while remaining:
                        block = handle.read(min(65536, remaining))
                        if not block:
                            break
                        self.wfile.write(block)
                        remaining -= len(block)

        def do_GET(self) -> None:
            self._send("GET")

        def do_HEAD(self) -> None:
            self._send("HEAD")

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Range")
            self.end_headers()

        def log_message(self, fmt: str, *args) -> None:
            return

    return Handler


def serve(port: int | None = None, root: Path | None = None) -> ThreadingHTTPServer:
    directory = root or data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port if port is not None else tile_port()), make_handler(directory))
    return server


def main() -> None:
    port = int(os.environ.get("AGRO_TILE_PORT", str(tile_port())))
    server = serve(port)
    print(f"тайлы: http://127.0.0.1:{server.server_address[1]}/")
    server.serve_forever()


if __name__ == "__main__":
    main()
