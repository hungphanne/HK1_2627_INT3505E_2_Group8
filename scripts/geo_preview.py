"""Serve the Leaflet preview and proxy its read-only API calls."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import urlopen


PAGE = Path(__file__).with_name("geo_preview.html")
ROUTE = re.compile(r"/api/v1/hotels(?:/[0-9a-f-]{36}/nearby-places)?")


class PreviewHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.read_bytes())
            return
        if not ROUTE.fullmatch(path.path):
            self.send_error(404)
            return
        try:
            upstream = urlopen(f"http://127.0.0.1:{self.server.gateway}{self.path}", timeout=10)
        except HTTPError as exc:
            upstream = exc
        except (URLError, TimeoutError):
            self.send_error(502, "Gateway unavailable")
            return
        with upstream:
            body = upstream.read()
            self.send_response(upstream.status)
            for name in ("Content-Type", "X-HotelGenie-Places-Origin"):
                if name in upstream.headers:
                    self.send_header(name, upstream.headers[name])
            self.end_headers()
            self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway-port", type=int, default=18174)
    parser.add_argument("--port", type=int, default=18175)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler) as server:
        server.gateway = args.gateway_port
        print(f"http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
