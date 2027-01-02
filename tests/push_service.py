"""A push service on this computer for the tests, in place of the real ones, which no test may reach."""
import base64
import contextlib
import http.client
import http.server
import json
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import outside
import push

# The browser of the example in RFC 8291, so that the tests can read what it gets.
PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
KEYS = dict(p256dh="BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", auth="BTBZMqHH6r4Tts7J_aSIgg")


def subscription(name="one"):
    return dict(endpoint=f"https://push.example.net/{name}", expirationTime=None, keys=KEYS)


def opened(body, authorization=""):
    done = subprocess.run(["node", str(Path(__file__).with_name("open_push.cjs"))], input=json.dumps(dict(
        body=body, authorization=authorization, privateKey=PRIVATE, publicKey=KEYS["p256dh"], auth=KEYS["auth"])), capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


class PushService:
    """got: the requests. answers: {name of a browser: status}, or 201. wait: seconds before each answer, or between the
    bytes of an answer that never ends, with drip."""

    def __init__(self):
        self.got, self.answers, self.wait, self.drip, service = [], {}, 0, False, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                service.got.append(dict(path=self.path, headers=dict(self.headers), body=base64.urlsafe_b64encode(body).decode().rstrip("=")))
                # Many tests replace time.sleep.
                threading.Event().wait(service.wait)
                with contextlib.suppress(OSError):
                    while service.drip:
                        self.wfile.write(b"H")
                        threading.Event().wait(service.wait)
                self.send_response(service.answers.get(self.path[1:], 201))
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # A client that gave up is part of the tests.
        self.server.handle_error = lambda *args: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def connect(self, host, limit):
        # The real one refuses this computer, so only the tests replace it. The name is checked as before.
        outside.public(host)
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=limit)
        connection.connect()
        return connection

    def patches(self):
        """What a test has to replace: where a name leads to, and the connection."""
        real = outside.socket.getaddrinfo
        return [patch.object(outside, "connect", self.connect), patch.object(outside.socket, "getaddrinfo", side_effect=lambda host, port, *args, **more: (
            [(2, 1, 6, "", ("93.184.216.34", port))] if host == "push.example.net" else real(host, port, *args, **more)))]

    def texts(self):
        return [opened(r["body"])["text"] for r in self.got]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
