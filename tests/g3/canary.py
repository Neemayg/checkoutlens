"""Test-only canary for the G3 network tests: an HTTP server on a private lab
address. Every request that reaches it is printed as a CANARY-HIT line. The G3
script fails if any hit appears, because every route to it must be refused."""

import socketserver
import sys


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        line = self.rfile.readline(2048).decode(errors="replace").strip()
        print(f"CANARY-HIT from {self.client_address[0]}: {line}", flush=True)
        self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\ncanary")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    with socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler) as srv:  # noqa: S104
        print(f"canary listening on {port}", flush=True)
        srv.serve_forever()
