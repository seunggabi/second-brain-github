import base64
import contextlib
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from starlette.testclient import TestClient

import brain
import dashboard
import outside
import push
import reminders
import store
from tests import push_service
from tests.push_service import PushService, subscription
from tests.test_brain import RepositoryTest

SECRET = "the roof costs 9000"


class PushCase(RepositoryTest):
    def setUp(self):
        super().setUp()
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.service = PushService()
        self.addCleanup(self.service.close)
        shown = patch.object(reminders, "notify")
        for item in (patch.object(push.profiles, "base", lambda: self.home / "own"), *self.service.patches()):
            item.start()
            self.addCleanup(item.stop)
        self.shown = shown.start()
        self.addCleanup(shown.stop)

    def turn_on(self, *names):
        for name in names or ("one",):
            found = push.on(subscription(name), push.key()["key"])
        return found

    def due(self, text=SECRET):
        return brain.remember(text, "secret-project", when=brain.today())["id"]


class SealTest(unittest.TestCase):
    def test_the_reader_of_the_tests_opens_the_example_of_rfc_8291(self):
        body = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
                "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
        self.assertEqual(push_service.opened(body), dict(text="When I grow up, I want to be a watermelon"))

    def test_a_message_opens_and_its_signature_holds(self):
        made, other = push.node(None)[1], push.node(None)[1]
        browsers = [dict(endpoint=f"https://push.example.net/{n}", **push_service.KEYS) for n in range(2)]
        sealed = push.node(None, key=made["key"], public=made["public"], browsers=browsers, text="due")[1]
        first, second = (base64.urlsafe_b64decode(m["body"] + "==") for m in sealed)
        self.assertNotEqual(first[:16], second[:16], "each message has its own salt")
        self.assertNotEqual(first[21:86], second[21:86], "each message has its own key")
        found = push_service.opened(**sealed[0])
        self.assertEqual((found["text"], found["signed"], found["key"], found["head"]), ("due", True, made["public"], dict(typ="JWT", alg="ES256")))
        self.assertEqual(found["claims"]["aud"], "https://push.example.net")
        self.assertTrue(0 < found["claims"]["exp"] - time.time() < 86400)
        self.assertEqual(found["claims"]["sub"], "https://github.com/seunggabi/second-brain-github")
        forged = sealed[0]["authorization"].replace(made["public"], other["public"])
        self.assertFalse(push_service.opened(sealed[0]["body"], forged)["signed"])

    def test_a_browser_with_a_wrong_key_does_not_stop_the_others(self):
        made, good = push.node(None)[1], dict(endpoint="https://push.example.net/a", **push_service.KEYS)
        sealed = push.node(None, key=made["key"], public=made["public"], browsers=[dict(good, p256dh="B" + "A" * 86), good], text="due")[1]
        self.assertEqual([bool(m) for m in sealed], [False, True])

    def test_the_key_goes_through_standard_input(self):
        made = push.node(None)[1]
        with patch.object(push.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "node", b"", json.dumps(made).encode())) as run, \
                self.assertRaises(ValueError) as error:
            push.node(None, key=made["key"], public=made["public"], browsers=[], text="due")
        self.assertNotIn(made["key"]["d"], repr(run.call_args.args))
        self.assertIn(made["key"]["d"].encode(), run.call_args.kwargs["input"])
        self.assertNotIn("env", run.call_args.kwargs)
        self.assertNotIn(made["key"]["d"], str(error.exception))
        self.assertTrue(error.exception.__suppress_context__)


class ReminderTest(PushCase):
    """One reminder is told once: by the browsers, or by the system when no push service took it."""

    def test_off_until_a_browser_is_turned_on(self):
        self.due()
        self.assertEqual((reminders.remind(), self.shown.call_count, self.service.got), (1, 1, []))
        self.assertFalse(push.path().exists())

    def test_a_push_takes_the_place_of_the_notification_and_says_nothing_about_the_note(self):
        self.turn_on()
        key = self.due()
        self.assertEqual((reminders.remind(show_text=True), reminders.remind()), (1, 0))
        self.shown.assert_not_called()
        sent, = self.service.got
        self.assertEqual(self.service.texts(), ["due"])
        self.assertEqual((sent["headers"]["TTL"], sent["headers"]["Content-Encoding"]), ("86400", "aes128gcm"))
        for private in (SECRET, "secret-project", key, "user/notes", push.read()["key"]["d"]):
            self.assertNotIn(private, json.dumps(sent))

    def test_each_browser_is_told_once(self):
        self.turn_on("one", "two")
        self.due()
        self.service.answers["two"] = 500
        self.assertEqual((reminders.remind(), reminders.remind()), (1, 0))
        self.assertEqual([r["path"] for r in self.service.got], ["/one", "/two"])
        self.shown.assert_not_called()
        self.assertEqual(len(push.read()["browsers"]), 2, "only 404 and 410 say that a browser is gone")

    def test_the_notification_comes_when_no_service_took_the_message(self):
        for answer in (301, 400, 403, 429, 503):
            with self.subTest(answer):
                self.turn_on()
                self.service.got.clear()
                self.shown.reset_mock()
                self.service.answers["one"] = answer
                self.due(f"note {answer}")
                self.assertTrue(reminders.remind())
                self.assertEqual(reminders.remind(), 0)
                self.assertEqual((self.shown.call_count, len(self.service.got)), (1, 1), "a redirect is not followed")
                self.assertTrue(push.page("https://push.example.net/one")["failed"] == "due")

    def test_a_browser_that_is_gone_is_removed(self):
        for answer in (404, 410):
            with self.subTest(answer):
                self.turn_on("one", "two")
                self.service.answers = dict(one=answer)
                self.due(f"note {answer}")
                reminders.remind()
                self.assertEqual([b["endpoint"] for b in push.read()["browsers"]], ["https://push.example.net/two"])
                self.shown.assert_not_called()
        self.service.answers = dict(two=410)
        self.due("the last one")
        reminders.remind()
        self.shown.assert_called_once()
        self.assertFalse(push.path().exists(), "the key goes with the last browser")

    def test_a_service_that_does_not_answer(self):
        self.turn_on()
        for drip, wait in ((False, 3), (True, 0.05)):
            with self.subTest(drip=drip), patch.object(push, "LIMIT", 0.3):
                self.shown.reset_mock()
                self.service.drip, self.service.wait = drip, wait
                self.due(f"note {drip}")
                started = time.monotonic()
                reminders.remind()
                self.assertLess(time.monotonic() - started, 2.5)
                self.shown.assert_called_once()

    def test_without_node_the_notification_comes(self):
        self.turn_on()
        state = push.read()
        push.maintenance.save(push.path(), dict(state, node="/gone/node"))
        self.due()
        with patch.object(push.shutil, "which", return_value=None):
            reminders.remind()
        self.shown.assert_called_once()
        self.assertEqual(reminders.remind(), 0)

    def test_another_program_at_the_remembered_path(self):
        self.turn_on()
        for answer in ("null", "{}", "[1]", "[]", '[{"body": 1, "authorization": "a"}]', "no json"):
            with self.subTest(answer):
                self.shown.reset_mock()
                self.due(f"note {answer}")
                with patch.object(push.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, answer.encode())):
                    reminders.remind()
                    with self.assertRaisesRegex(ValueError, "Node.js"):
                        push.node(None)
                self.shown.assert_called_once()
                self.assertEqual(reminders.remind(), 0)
        self.assertEqual(self.service.got, [])

    def test_a_test_on_the_page_tells_the_scheduler_where_node_is_now(self):
        self.turn_on()
        push.maintenance.save(push.path(), dict(push.read(), node="/gone/node"))
        push.test(subscription()["endpoint"])
        self.due()
        with patch.dict(os.environ, PATH="/usr/bin:/bin"), patch.object(push.shutil, "which", return_value=None):
            reminders.remind()
        self.assertEqual(self.service.texts(), ["try", "due"])

    def test_the_short_path_of_a_scheduler_is_enough(self):
        self.turn_on()
        self.due()
        with patch.dict(os.environ, PATH="/usr/bin:/bin"):
            reminders.remind()
        self.assertEqual(self.service.texts(), ["due"])

    def test_a_file_that_cannot_be_written_does_not_repeat_a_reminder(self):
        self.turn_on()
        self.due()
        with patch.object(push.maintenance, "save", side_effect=OSError("disk full")):
            self.assertEqual(reminders.remind(), 1)
        self.assertEqual((reminders.remind(), len(self.service.got), self.shown.call_count), (0, 1, 0))

    def test_turned_off_while_a_message_is_on_its_way(self):
        self.turn_on()
        real = push.post

        def meanwhile(*args):
            push.off("https://push.example.net/one")
            return real(*args)
        self.due()
        with patch.object(push, "post", meanwhile):
            reminders.remind()
        self.assertFalse(push.path().exists())


class AddressTest(PushCase):
    """The address comes from the browser, so it must not lead this program to another server of this computer or network."""

    def test_only_https_with_a_name(self):
        for address in ("http://push.example.net/a", "https://push.example.net:8443/a", "https://me@push.example.net/a", "https://[::1]/a", "https://localhost/a",
                        "https://2130706433/a", "https://push.example.net", "https://push.example.net/a b", "https://push.example.net/a\r\nX: 1", "https://push.example.net/a#b",
                        "https://push.example.net\\@other.example/a", "file:///etc/hosts", "https://push.example.net/" + "a" * 2001, "", None, 7):
            with self.subTest(address), self.assertRaisesRegex(ValueError, "no address of a push service"):
                push.on(dict(subscription(), endpoint=address), push.key()["key"])
        with patch.object(outside.socket, "getaddrinfo") as looked:
            for host in ("127.1", "0xa.1", "127.0.0.1", "0x7f.0x1", "93.184.216.34"):
                with self.subTest(host), self.assertRaises(ValueError):
                    push.on(dict(subscription(), endpoint=f"https://{host}/a"), push.key()["key"])
            looked.assert_not_called()
        for keys in (None, {}, dict(push_service.KEYS, auth="short"), dict(push_service.KEYS, p256dh="B" * 90)):
            with self.subTest(keys), self.assertRaisesRegex(ValueError, "no address of a push service"):
                push.on(dict(subscription(), keys=keys), push.key()["key"])
        self.assertEqual(push.read()["browsers"], [])

    def test_no_name_that_leads_to_this_computer_or_a_private_network(self):
        for address in ("127.0.0.1", "0.0.0.0", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "224.0.0.1", "255.255.255.255",
                        "::1", "::", "fe80::1%en0", "fc00::1", "ff0e::1", "::ffff:10.0.0.1", "64:ff9b::a00:1", "2002:a00:1::", "2001:db8::1"):
            # One wrong address among good ones is enough.
            found = [(2, 1, 6, "", (a, 443)) for a in ("93.184.216.34", address)]
            with self.subTest(address), patch.object(outside.socket, "getaddrinfo", return_value=found):
                with self.assertRaises(ValueError):
                    push.on(subscription(), push.key()["key"])
                with self.assertRaises(ValueError):
                    outside.public("push.example.net")
        with patch.object(outside.socket, "getaddrinfo", return_value=[(2, 1, 6, "", (a, 443)) for a in ("93.184.216.34", "2606:4700::1111")]):
            self.assertEqual(outside.public("push.example.net"), ["93.184.216.34", "2606:4700::1111"])

    def test_a_name_that_leads_elsewhere_later_is_refused_when_sending(self):
        self.turn_on()
        self.due()
        with patch.object(outside.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            reminders.remind()
        self.assertEqual(self.service.got, [])
        self.shown.assert_called_once()

    def test_an_address_that_was_written_into_the_file_is_checked_too(self):
        self.turn_on()
        state = push.read()
        state["browsers"][0]["endpoint"] = "http://127.0.0.1/a"
        push.maintenance.save(push.path(), state)
        self.assertEqual((push.read(), push.send(push.DUE), self.service.got), (None, 0, []))
        with self.assertRaises(ValueError):
            push.post("http://127.0.0.1/a", {})


class ConnectTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("openssl"), "needs a certificate of its own")
    def test_the_connection_uses_the_checked_address_and_the_certificate_of_the_name(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        files = [str(Path(folder.name, n)) for n in ("key", "cert")]
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", files[0], "-out", files[1], "-days", "2",
                        "-subj", "/CN=push.example.net", "-addext", "subjectAltName=DNS:push.example.net"], check=True, capture_output=True)
        service = PushService()
        self.addCleanup(service.close)
        inside = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        inside.load_cert_chain(files[1], files[0])
        service.server.socket = inside.wrap_socket(service.server.socket, server_side=True)
        asked, real, context = [], socket.create_connection, ssl.create_default_context(cafile=files[1])

        def create(address, *args, **more):
            asked.append(address)
            return real(("127.0.0.1", service.server.server_port), *args, **more)
        message = dict(body="aGk", authorization="vapid t=a, k=b")
        with patch.object(outside.socket, "create_connection", create), patch.object(outside, "public", return_value=["93.184.216.34"]):
            with self.assertRaises(ssl.SSLCertVerificationError):
                push.post("https://push.example.net/a", message)
            with patch.object(outside.ssl, "create_default_context", return_value=context):
                self.assertEqual(push.post("https://push.example.net/a?b=c", message), 201)
                with self.assertRaises(ssl.SSLCertVerificationError):
                    push.post("https://other.example.net/a", message)
        self.assertEqual(asked, [("93.184.216.34", 443)] * 3)
        self.assertEqual([r["path"] for r in service.got], ["/a?b=c"])
        self.assertEqual(service.got[0]["headers"]["Host"], "push.example.net")


class PageTest(PushCase):
    """What the page can ask for."""

    def setUp(self):
        super().setUp()
        self.client = TestClient(dashboard.app, base_url="http://" + dashboard.ADDRESS, headers={"origin": "http://" + dashboard.ADDRESS, "x-brain-token": dashboard.TOKEN})

    def call(self, action, status=200, **fields):
        answer = self.client.post("/api", json=dict(action=action, **fields))
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def test_on_test_and_off(self):
        one, two = (subscription(n)["endpoint"] for n in ("one", "two"))
        self.assertEqual(self.call("push", endpoint=""), dict(on=False, others=0, failed=""))
        self.assertFalse((self.home / "own").exists(), "looking makes no key")
        key = self.call("push_key")["key"]
        self.assertEqual(self.call("push_key")["key"], key)
        self.assertEqual(self.call("push_on", subscription=subscription("one"), key=key), dict(on=True, others=0, failed=""))
        self.call("push_on", subscription=subscription("one"), key=key)
        self.assertEqual(self.call("push_on", subscription=subscription("two"), key=key)["others"], 1)
        self.call("push_test", endpoint=two)
        self.assertEqual(([r["path"] for r in self.service.got], self.service.texts()), (["/two"], ["try"]))
        self.service.answers["two"] = 410
        self.assertIn("did not take the test", self.call("push_test", 400, endpoint=two)["error"])
        self.assertEqual(self.call("push", endpoint=two), dict(on=False, others=1, failed="try"))
        self.assertEqual(self.call("push_off", endpoint=one), dict(on=False, others=0, failed=""))
        self.assertFalse(push.path().exists())
        self.assertIn("turned off in the meantime", self.call("push_on", 400, subscription=subscription("one"), key=key)["error"])

    def test_everywhere_and_the_limit(self):
        self.turn_on(*map(str, range(push.BROWSERS)))
        with self.assertRaisesRegex(ValueError, "Ten browsers"):
            push.on(subscription("more"), push.key()["key"])
        self.assertEqual(push.off("", everywhere=True), dict(on=False, others=0, failed=""))
        self.assertFalse(push.path().exists())

    def test_the_file_is_private_and_nothing_tells_what_it_holds(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said), self.assertLogs(level="DEBUG") as logged:
            answers = [self.call("push_key"), self.call("push_on", subscription=subscription(), key=push.key()["key"]), self.call("push_test", endpoint=subscription()["endpoint"])]
            self.service.answers["one"] = 500
            answers.append(self.call("push_test", 400, endpoint=subscription()["endpoint"]))
            self.due()
            reminders.main([])
        if os.name != "nt":
            self.assertEqual([oct(p.stat().st_mode & 0o777) for p in (push.path(), push.path().parent)], ["0o600", "0o700"])
        for private in (push.read()["key"]["d"], "push.example.net", push_service.KEYS["auth"]):
            self.assertNotIn(private, json.dumps(answers) + said.getvalue() + "".join(logged.output) + json.dumps(self.github.files))

    def test_without_node_it_stays_off_and_says_so(self):
        with patch.object(push.shutil, "which", return_value=None):
            self.assertIn("Node.js 18.3 or newer", self.call("push_key", 400)["error"])
        self.assertFalse(push.path().exists())

    def test_the_policy_allows_one_worker_and_nothing_else_new(self):
        address = "http://" + dashboard.ADDRESS
        for path in ("/", "/clip", "/push.js"):
            answer = self.client.get(path)
            self.assertRegex(answer.headers["content-security-policy"], (
                r"^default-src 'none'; style-src 'nonce-([\w-]{22})'; script-src 'nonce-\1'; connect-src 'self'; "
                rf"worker-src {address}/push\.js; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; require-trusted-types-for 'script'$"))
            self.assertNotIn("service-worker-allowed", answer.headers)
            self.assertEqual((answer.headers["cache-control"], answer.headers["x-frame-options"]), ("no-store", "DENY"))

    def test_the_worker_only_shows_a_message_and_takes_the_click(self):
        answer = self.client.get("/push.js", headers={"Accept-Language": "ko"})
        self.assertTrue(answer.headers["content-type"].startswith("text/javascript"))
        self.assertIn("기한이 된 것이 있습니다", answer.text)
        self.assertEqual(sorted(re.findall(r"addEventListener\('(\w+)'", answer.text)), ["notificationclick", "push"])
        self.assertNotRegex(answer.text, "fetch|caches|importScripts|" + re.escape(dashboard.TOKEN))


if __name__ == "__main__":
    unittest.main()
