"""A calendar service with TLS on this computer for the tests, in place of the real ones, which no test may reach."""
import contextlib
import http.server
import socket
import ssl
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import outside

HOST, OTHER, WRONG = "calendar.example.net", "files.example.net", "wrong.example.net"
SECRET_PART = "private-5ecre7c0de"
ADDRESS = f"https://{HOST}/ical/me%40example.net/{SECRET_PART}/basic.ics"
IP = "93.184.216.34"


class CalendarService:
    """answers: {path: (status, headers, body)}, or a function that writes the answer. names: {host: [addresses]}, or a function for them.

    asked: where the program connected to. got: (path, headers) of each request.
    """

    def __init__(self, folder):
        self.answers, self.asked, self.got, self.stop, service = {}, [], [], threading.Event(), self
        self.names = {HOST: [IP], OTHER: [IP], WRONG: [IP]}
        key, cert = (str(Path(folder, n)) for n in ("key", "cert"))
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", key, "-out", cert, "-days", "2",
                        "-subj", f"/CN={HOST}", "-addext", f"subjectAltName=DNS:{HOST},DNS:{OTHER}"], check=True, capture_output=True)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                service.got.append((self.path, dict(self.headers)))
                answer = service.answers.get(self.path, (404, {}, b"<html>gone</html>"))
                with contextlib.suppress(OSError):
                    if callable(answer):
                        return answer(self)
                    status, headers, body = answer
                    self.send_response(status)
                    for name, value in {"Content-Length": str(len(body)), **headers}.items():
                        self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *args: None
        inside = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        inside.load_cert_chain(cert, key)
        # The handshake belongs to the thread of the request, so that one that fails does not stop the others.
        self.server.socket = inside.wrap_socket(self.server.socket, server_side=True, do_handshake_on_connect=False)
        self.trusted = ssl.create_default_context(cafile=cert)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def patches(self):
        look, create = socket.getaddrinfo, socket.create_connection

        def found(host, port, *args, **more):
            if host not in self.names:
                return look(host, port, *args, **more)
            addresses = self.names[host]
            return [(2, 1, 6, "", (a, port)) for a in (addresses() if callable(addresses) else addresses)]

        def connected(address, *args, **more):
            if address[1] != 443:
                return create(address, *args, **more)
            self.asked.append(address[0])
            return create(("127.0.0.1", self.server.server_port), *args, **more)
        return [patch.object(outside.socket, "getaddrinfo", found), patch.object(outside.socket, "create_connection", connected),
                patch.object(outside.ssl, "create_default_context", return_value=self.trusted)]

    def close(self):
        self.stop.set()
        self.server.shutdown()
        self.server.server_close()
