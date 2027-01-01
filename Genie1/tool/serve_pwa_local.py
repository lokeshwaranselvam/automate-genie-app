"""Serve the PWA and proxy ERP on one loopback origin for local Chrome testing.

Run: python tool/serve_pwa_local.py --build
Production .env and build artifacts are never rewritten by this server.
"""
import argparse
import http.client
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import re
import ssl
import subprocess
import sys
from urllib.parse import unquote, urlsplit

from build_pwa import ROOT, public_environment

APP_PATH = "/genie/"
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate",
               "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"}
PAGE_TYPES = {"text/html", "application/xhtml+xml", "text/javascript",
              "application/javascript", "text/css"}


def local_page_urls(body, upstream_origin, local_origin):
    """Route exact ERP URLs in page scripts through this authenticated proxy.

    JSON API responses and downloads are never processed by this function.
    An unrelated domain sharing the ERP hostname prefix must stay unchanged.
    """
    pattern = re.escape(upstream_origin.encode()) + rb"(?=[/\x3f\x23\s\x22\x27\x60<>)}\]]|$)"
    return re.sub(pattern, lambda _match: local_origin.encode(), body)


class LocalPwaServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, output, values, *, host="127.0.0.1", public_origin=None,
                 cert=None, key=None, dev_tunnel=False):
        site, api = urlsplit(values["SITE_URL"]), urlsplit(values["URL"])
        if site.scheme != "https" or site.path not in ("", "/") or site.username or site.password:
            raise ValueError("SITE_URL must be an HTTPS ERP origin without credentials.")
        if api.scheme != "https" or api.netloc != site.netloc or not api.path.startswith("/api/method/") or api.query or api.fragment:
            raise ValueError("URL must name an API method module on SITE_URL.")
        self.output = Path(output).resolve()
        self.upstream = site
        self.erp_origin = f"https://{site.netloc}"
        if bool(cert) != bool(key):
            raise ValueError("Supply both --cert and --key.")
        if public_origin:
            origin = urlsplit(public_origin)
            if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
                    or origin.path not in ("", "/") or origin.query or origin.fragment):
                raise ValueError("--public-origin must be an HTTPS origin without a path or credentials.")
        if host != "127.0.0.1" and not (public_origin and cert):
            raise ValueError("LAN hosting requires HTTPS: supply --public-origin, --cert and --key.")
        if dev_tunnel and (host != "127.0.0.1" or not public_origin or cert):
            raise ValueError("--dev-tunnel requires loopback HTTP and an exact HTTPS --public-origin.")
        self.dev_tunnel = dev_tunnel
        context = None
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert, key)
        super().__init__((host, port), LocalPwaHandler)
        if context:
            self.socket = context.wrap_socket(self.socket, server_side=True)
        self.local_origin = public_origin.rstrip("/") if public_origin else f"{'https' if cert else 'http'}://localhost:{self.server_port}"
        local_values = dict(values, SITE_URL=self.local_origin + "/",
                            URL=self.local_origin + api.path,
                            WEB_PROXY_ERP_ORIGIN=self.erp_origin)
        self.environment = "".join(f"{key}={value}\n" for key, value in local_values.items()).encode()


class LocalPwaHandler(SimpleHTTPRequestHandler):
    # No request bodies, cookies, tokens, usernames, or query strings in logs.
    def log_message(self, *_args):
        pass

    def _reply(self, status, body=b"", content_type="text/plain; charset=utf-8", location=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self):
        server = self.server
        local = urlsplit(server.local_origin)
        internal_origins = {f"http://localhost:{server.server_port}", f"http://127.0.0.1:{server.server_port}"}
        forwarded = (server.dev_tunnel and self.client_address[0] in ("127.0.0.1", "::1")
                     and self.headers.get("Host") in {urlsplit(value).netloc for value in internal_origins})
        # Reject DNS rebinding and requests initiated by unrelated websites.
        if self.headers.get("Host") != local.netloc and not forwarded:
            return self._reply(403, b"Use the printed test URL.")
        origin = self.headers.get("Origin")
        if forwarded and origin in internal_origins:
            self.headers.replace_header("Origin", server.local_origin)
            origin = server.local_origin
        if origin and origin != server.local_origin:
            return self._reply(403, b"Cross-origin requests are not allowed.")
        referer = self.headers.get("Referer")
        if forwarded and referer:
            for internal_origin in internal_origins:
                if referer == internal_origin or referer.startswith(internal_origin + "/"):
                    self.headers.replace_header("Referer", server.local_origin + referer[len(internal_origin):])
                    break
        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc or not self.path.startswith("/") or self.path.startswith("//"):
            return self._reply(400, b"An origin-relative path is required.")
        # Chrome may retain a cross-site initiator when navigating from a link
        # or redirect. Allow only top-level GET navigation to public entry pages;
        # cross-site API calls, subresources and form submissions stay blocked.
        shell_navigation = (
            self.command == "GET"
            and parsed.path in (
                "/", APP_PATH, APP_PATH + "index.html",
                APP_PATH + "face/diagnostics.html",
                APP_PATH + "face/human_diagnostics.html",
                APP_PATH + "face/faceres_diagnostics.html",
            )
            and self.headers.get("Sec-Fetch-Mode") == "navigate"
            and self.headers.get("Sec-Fetch-Dest") == "document"
            and not (parsed.path == "/" and parsed.query)
        )
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and not shell_navigation:
            return self._reply(403, b"Cross-site requests are not allowed.")
        # frappe.call also uses /?cmd=method for GET and / with a form body
        # for POST. Those are ERP API requests, not PWA entry navigation.
        if parsed.path == "/" and self.command in ("GET", "HEAD") and not parsed.query:
            return self._reply(302, location=APP_PATH)
        if parsed.path.startswith(APP_PATH):
            if self.command not in ("GET", "HEAD"):
                return self._reply(405)
            name = unquote(parsed.path[len(APP_PATH):]) or "index.html"
            if name == "assets/.env":
                return self._reply(200, server.environment)
            if name == "pwa-sw.js":
                # Local testing must not retain a stale environment in shell caches.
                body = ("self.addEventListener('install',()=>self.skipWaiting());"
                        "self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));").encode()
                return self._reply(200, body, "application/javascript")
            path = (server.output / name).resolve()
            if not path.is_relative_to(server.output) or not path.is_file():
                return self._reply(404)
            return self._reply(200, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self._proxy()

    def _proxy(self):
        server = self.server
        if self.headers.get("Transfer-Encoding"):
            return self._reply(400, b"Chunked request bodies are not supported.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._reply(400)
        if not 0 <= length <= 64 * 1024 * 1024:
            return self._reply(413)
        body = self.rfile.read(length) if length else None
        excluded = HOP_HEADERS | {"host", "accept-encoding"}
        excluded.update(part.strip().lower() for part in self.headers.get("Connection", "").split(","))
        headers = {key: value for key, value in self.headers.items() if key.lower() not in excluded}
        headers["Host"] = server.upstream.netloc
        headers["Accept-Encoding"] = "identity"
        # Map only this local origin. Frappe still validates the real CSRF token.
        for key in list(headers):
            if key.lower() in ("origin", "referer"):
                value = headers[key]
                if value == server.local_origin or value.startswith(server.local_origin + "/"):
                    headers[key] = server.erp_origin + value[len(server.local_origin):]
        connection = http.client.HTTPSConnection(server.upstream.hostname, server.upstream.port, timeout=45)
        started = False
        try:
            connection.request(self.command, self.path, body, headers)
            response = connection.getresponse()
            response_headers = response.getheaders()
            response_type = next((value.split(";", 1)[0].strip().lower()
                                  for key, value in response_headers
                                  if key.lower() == "content-type"), "")
            encoding = next((value.strip().lower() for key, value in response_headers
                             if key.lower() == "content-encoding"), "identity")
            rewritten_body = None
            if self.command != "HEAD" and response_type in PAGE_TYPES and encoding in ("", "identity"):
                # Rewrite before inline/external page scripts execute. The
                # browser now uses its local HttpOnly session cookie by default.
                rewritten_body = local_page_urls(response.read(), server.erp_origin, server.local_origin)
            self.send_response(response.status)
            started = True
            excluded = HOP_HEADERS | {"content-length", "cache-control"}
            excluded.update(part.strip().lower() for part in (response.getheader("Connection") or "").split(","))
            if rewritten_body is not None:
                excluded.update({"etag", "content-md5", "digest"})
            for key, value in response_headers:
                if key.lower() in excluded:
                    continue
                if key.lower() == "set-cookie":
                    # Browser-owned localhost cookies; preserve Secure/HttpOnly/SameSite.
                    value = re.sub(r";\s*Domain=[^;]*", "", value, flags=re.I)
                elif key.lower() == "location":
                    if value == server.erp_origin or value.startswith(server.erp_origin + "/"):
                        value = server.local_origin + value[len(server.erp_origin):]
                self.send_header(key, value)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                if rewritten_body is not None:
                    self.wfile.write(rewritten_body)
                else:
                    while chunk := response.read(64 * 1024):
                        self.wfile.write(chunk)
        except (OSError, http.client.HTTPException):
            # Do not log credentials or disclose upstream exception details.
            if not started:
                self._reply(502, b"ERP could not be reached. Check your connection and retry.")
            self.close_connection = True
        finally:
            connection.close()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _handle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--build", action="store_true", help="Rebuild the PWA before serving.")
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 for trusted LAN HTTPS testing.")
    parser.add_argument("--public-origin", help="Exact HTTPS browser origin for LAN or HTTPS port forwarding.")
    parser.add_argument("--cert", help="Local TLS certificate PEM file.")
    parser.add_argument("--key", help="Local TLS private key PEM file; never copy into build/web.")
    parser.add_argument("--dev-tunnel", action="store_true", help="Accept localhost host/origin rewriting from a loopback HTTPS dev-tunnel relay.")
    args = parser.parse_args()
    values = public_environment(ROOT / ".env")
    if args.build:
        subprocess.run([sys.executable, str(ROOT / "tool/build_pwa.py")], check=True)
    output = ROOT / "build/web"
    index = output / "index.html"
    if not index.is_file() or '<base href="/genie/">' not in index.read_text(encoding="utf-8"):
        parser.error("Build is missing or uses another base path. Run again with --build.")
    with LocalPwaServer(args.port, output, values, host=args.host,
                        public_origin=args.public_origin, cert=args.cert, key=args.key,
                        dev_tunnel=args.dev_tunnel) as server:
        print(f"Open {server.local_origin}{APP_PATH}", flush=True)
        print(f"ERP requests go to {server.erp_origin}; use your normal ERP account.", flush=True)
        print("Local test proxy. Ctrl+C stops the server. Production .env is unchanged.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
