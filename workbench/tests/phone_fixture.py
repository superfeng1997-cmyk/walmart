"""Isolated Tailscale CLI double for browser_phone.py. Only uses localhost, no user identity."""

import json
import os
import re
import ssl
import sys
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "office.test.ts.net"
OWNER = "owner@example.invalid"


def main():
    root = Path(os.environ["PHONE_TEST_ROOT"])
    state = root / "proxy.json"
    port = int(os.environ["PHONE_TEST_PORT"])
    args = sys.argv[1:]
    assert not any(k.startswith(("WM_", "HARBOR_")) for k in os.environ)
    if args == ["status", "--json"]:
        print(
            json.dumps(
                {
                    "BackendState": "Running",
                    "Self": {"DNSName": HOST + ".", "UserID": 99},
                    "User": {"99": {"LoginName": OWNER}},
                    "CertDomains": [HOST],
                }
            )
        )
        return
    if args == ["serve", "status", "--json"]:
        print(state.read_text() if state.exists() else "null")
        return
    assert len(args) == 3 and args[:2] == ["serve", f"--https={port}"]
    assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", args[2])
    target = int(args[2].rsplit(":", 1)[1])

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            conn = HTTPConnection("127.0.0.1", target, timeout=10)
            headers = {
                k: self.headers[k]
                for k in (
                    "Host",
                    "Origin",
                    "Cookie",
                    "X-Harbor-Phone",
                    "Content-Type",
                    "Content-Length",
                )
                if k in self.headers
            }
            headers.update({"X-Forwarded-Proto": "https", "Tailscale-User-Login": OWNER})
            body = self.rfile.read(int(headers.get("Content-Length", "0")))
            conn.request(self.command, self.path, body, headers)
            response = conn.getresponse()
            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("connection", "transfer-encoding", "server", "date"):
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(response.read())
            conn.close()

        do_POST = do_GET

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / "loopback.crt", root / "loopback.key")
    with ThreadingHTTPServer(("127.0.0.1", port), Proxy) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        config = {
            "TCP": {str(port): {"HTTPS": True}},
            "Web": {f"{HOST}:{port}": {"Handlers": {"/": {"Proxy": args[2]}}}},
        }
        prepared = root / "pending.json"
        prepared.write_text(json.dumps({"Foreground": {"test": config}}))
        prepared.replace(state)
        server.serve_forever()


if __name__ == "__main__":
    main()
