"""Run the local storefront and same-origin JSON API with python server.py."""
from __future__ import annotations

import argparse
import csv
import sqlite3
import json
import math
import os
import re
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from eyewear.store import Store, StoreError

WEB = (Path(__file__).resolve().parent / "web").resolve()
TYPES = {
    ".mp3": "audio/mpeg",
    ".wasm": "application/wasm", ".bin": "application/octet-stream",
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".avif": "image/avif", ".ico": "image/x-icon",
    ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".json": "application/json",
}


def read_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Invalid JSON number.")
    return number


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        # Avoid logging request paths, profile details, prescriptions and chat.
        pass

    def _send(self, status, body, mime="application/json; charset=utf-8", cookie=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600" if mime.startswith(("image/", "font/", "audio/")) else "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self)")
        self.send_header("X-Content-Type-Options", "nosniff")
        preview = self.server.server_address[0] == "0.0.0.0"
        if not preview:
            self.send_header("X-Frame-Options", "DENY")
        if cookie:
            # A trusted HTTPS preview may embed the app in a partitioned iframe.
            forwarded = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
            flags = ("Secure; SameSite=None; Partitioned" if preview and forwarded == "https"
                     else "SameSite=Strict")
            self.send_header("Set-Cookie", f"eyewear_session={cookie}; HttpOnly; {flags}; Path=/api")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise StoreError(415, "Expected application/json.")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise StoreError(400, "Send one JSON request body with a known length.")
        size = int(self.headers["Content-Length"])
        if not 0 < size <= 16_384:
            raise StoreError(413, "Request is empty or too large.")
        payload = json.loads(self.rfile.read(size).decode("utf-8"), parse_constant=read_number,
                             parse_float=read_number)
        if not isinstance(payload, dict):
            raise StoreError(400, "Expected one JSON object.")
        return payload

    def _static(self, path):
        if self.command not in ("GET", "HEAD"):
            raise StoreError(405, "Only GET is supported for assets.")
        relative = "index.html" if path == "/" else unquote(path[1:])
        if not re.fullmatch(r"[A-Za-z0-9_. /-]+", relative) or ".." in relative.split("/"):
            raise StoreError(404, "Asset unavailable.")
        file = (WEB / relative).resolve()
        mime = TYPES.get(file.suffix.lower())
        if not file.is_relative_to(WEB) or not mime or not file.is_file():
            raise StoreError(404, "Asset unavailable.")
        self._send(200, file.read_bytes(), mime)

    def _handle_request(self):
        try:
            port = self.server.server_port
            host = self.headers.get("Host", "").lower()
            preview = self.server.server_address[0] == "0.0.0.0"
            if not preview and host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise StoreError(403, "Open this demo through its local URL.")
            path = urlsplit(self.path).path
            if not path.startswith("/api/"):
                return self._static(path)
            if self.command not in ("GET", "HEAD"):
                origin = self.headers.get("Origin")
                trusted_origins = {"http://" + host}
                if preview:
                    # Bind all interfaces only on explicit request, behind a private proxy
                    # which replaces the forwarding headers with its own trusted values.
                    trusted_origins.add("https://" + host)
                    forwarded = self.headers.get("X-Forwarded-Host", "").split(",")[0].strip().lower()
                    if forwarded:
                        trusted_origins.update(("http://" + forwarded, "https://" + forwarded))
                if ((origin is not None and origin.lower() not in trusted_origins)
                        or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")):
                    raise StoreError(403, "Use this storefront to make changes.")
            data = self._read_json() if self.command == "POST" else {}
            jar = SimpleCookie(self.headers.get("Cookie", ""))
            old_id = jar["eyewear_session"].value if "eyewear_session" in jar else None
            session_id, response = self.server.store.request(old_id, self.command, path, data)
            self._send(200, response, cookie=session_id if old_id != session_id else None)
        except StoreError as error:
            failure = {"error": str(error)}
            if error.recovery is not None:
                failure["recovery"] = error.recovery
            self._send(error.status, failure)
        except (ValueError, CookieError, RecursionError, OverflowError):
            self._send(400, {"error": "Invalid request. Check your inputs and try again."})
        except (ConnectionError, TimeoutError):
            pass
        except Exception:
            self._send(500, {"error": "The local store could not verify this request."})

    do_GET = do_POST = do_DELETE = do_HEAD = _handle_request


class StoreServer(ThreadingHTTPServer):
    def __init__(self, port=8000, *, store=None, host="127.0.0.1", model=None):
        super().__init__((host, port), Handler)
        self.store = store or Store(model=model)

    def server_close(self):
        super().server_close()
        if hasattr(self, "store"):
            self.store.close()


def check_snapshot(store):
    """Exercise the public read path with a disposable shopper, without making a hold."""
    from eyewear.simulate import CITIES

    sid, state = store.request(None, "GET", "/api/state")
    try:
        data = state["dataset"]
        prices = {product["product_id"]: product["price_paise"] for product in state["products"]}
        if len(prices) != data["products"] or prices != dict(store.db.execute(
                "SELECT product_id,price_paise FROM products")):
            raise ValueError("Catalog does not match the public product list.")
        print(f"Catalog OK | {data['rows']} rows | {data['products']} products | "
              f"{data['incomplete_products']} incomplete | stock {data['mode']} | {data['tag']}", flush=True)
        cities = {r[0] for r in store.db.execute("SELECT DISTINCT city FROM routes")}
        for city in CITIES:
            if city not in cities:
                continue
            for category in ("eyeglasses", "sunglasses"):
                text = f"show 3 {category} in {city} within 30 days under 100000 zero power use my fit"
                _, result = store.request(sid, "POST", "/api/assistant", {"text":text,"restart":True})
                if result["status"] != "matches":
                    continue
                _, quote = store.request(sid, "POST", "/api/assistant", {"text":"Show #1"})
                cart = quote.get("cart") or {}
                if (quote["status"] != "cart" or cart != result["matches"][0]["cart"]
                        or cart["pricing"]["frame_paise"] != prices.get(cart["product_id"])
                        or store.request(sid, "GET", "/api/cart")[1]["cart"] is not None):
                    raise ValueError("The quote check failed. Verify the input and retry.")
                print("Chat and quote OK | no stock reserved.", flush=True)
                return
        print("No quote verified for the demo fit and cities. Review stock, routes and dimensions.", flush=True)
    finally:
        with store.lock:
            store.sessions.pop(sid, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "8000"))
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1", "0.0.0.0"),
                        help="Use 0.0.0.0 only behind a trusted private preview proxy.")
    parser.add_argument("--ollama", metavar="MODEL", help="Optional installed local Ollama model")
    parser.add_argument("--open", action="store_true", help="Open the local store in the default browser.")
    parser.add_argument("--catalog", type=Path, help="ODIN purchases or supported product CSV.")
    parser.add_argument("--stock", type=Path, help="Full stock snapshot CSV, requires --routes.")
    parser.add_argument("--routes", type=Path, help="Full delivery snapshot CSV, requires --stock.")
    parser.add_argument("--check-only", action="store_true", help="Check the data and probe a quote, then exit.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Choose a port between 0 and 65535.")
    try:
        store = Store(model=args.ollama, catalog=args.catalog, stock_path=args.stock, routes_path=args.routes)
        if args.check_only or args.catalog or args.stock:
            check_snapshot(store)
        if args.check_only:
            store.close()
            return
    except (OSError, ValueError, StoreError, csv.Error, sqlite3.Error) as error:
        parser.error(f"Cannot load or check data ({error}). Verify CSV paths, schema and timestamps.")
    try:
        with StoreServer(args.port, host=args.host, store=store) as server:
            if args.host == "0.0.0.0":
                print("Warning: accepting connections on all interfaces. Keep this demo private.")
            print(f"Open http://127.0.0.1:{server.server_port}/  |  Press Ctrl+C to stop.", flush=True)
            print("Local demo only. Use fictional measurements and prescriptions.", flush=True)
            if args.open:
                import webbrowser
                webbrowser.open(f"http://127.0.0.1:{server.server_port}/")
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.error(f"Cannot start the local server ({error}). Try python server.py --port 8001")


if __name__ == "__main__":
    main()
