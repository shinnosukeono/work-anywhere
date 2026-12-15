import hashlib
import http.client
import json
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import app
from thread_pins import MAX_PINNED, PinFull, PinStore


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name) / "pinned-threads"
        self.store = PinStore(self.directory)

    def test_add_remove_keep_order_and_are_idempotent(self):
        self.assertEqual(self.store.get("alice"), [])
        self.assertEqual(self.store.set("alice", "t2", True), ["t2"])
        self.assertEqual(self.store.set("alice", "218:t9", True), ["t2", "218:t9"])
        self.assertEqual(self.store.set("alice", "t2", True), ["t2", "218:t9"])
        self.assertEqual(self.store.set("alice", "t1", True), ["t2", "218:t9", "t1"])
        self.assertEqual(self.store.set("alice", "t2", False), ["218:t9", "t1"])
        self.assertEqual(self.store.set("alice", "missing", False), ["218:t9", "t1"])
        self.assertEqual(PinStore(self.directory).get("alice"), ["218:t9", "t1"])

    def test_accounts_are_separate_files_named_by_hash(self):
        self.store.set("alice", "t1", True)
        self.store.set("张三", "t9", True)
        self.assertEqual(self.store.get("bob"), [])
        self.assertEqual(self.store.get("alice"), ["t1"])
        self.assertEqual(self.store.get("张三"), ["t9"])
        name = hashlib.sha256("张三".encode("utf-8")).hexdigest()[:32] + ".json"
        self.assertEqual(json.loads((self.directory / name).read_text(encoding="utf-8")),
                         {"pinned_threads": ["t9"]})
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()),
                         sorted([name, hashlib.sha256(b"alice").hexdigest()[:32] + ".json"]))

    def test_damaged_files_read_as_empty(self):
        self.directory.mkdir()
        for content in ("{", "[]", '{"pinned_threads": "t1"}', '{"pinned_threads": ["t1", 2]}', "\xff"):
            self.store.path("alice").write_text(content, encoding="utf-8")
            self.assertEqual(self.store.get("alice"), [])
        self.assertEqual(self.store.set("alice", "t1", True), ["t1"])

    def test_transient_read_failure_does_not_replace_existing_pins(self):
        from unittest.mock import patch
        self.store.set("alice", "t1", True)
        with patch.object(Path, "read_text", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                self.store.set("alice", "t2", True)
        self.assertEqual(self.store.get("alice"), ["t1"])

    def test_limit_counts_new_keys_only(self):
        keys = [f"t{n}" for n in range(MAX_PINNED)]
        self.directory.mkdir()
        self.store.path("alice").write_text(json.dumps({"pinned_threads": keys}), encoding="utf-8")
        with self.assertRaises(PinFull):
            self.store.set("alice", "one-more", True)
        self.assertEqual(self.store.set("alice", "t0", True), keys)
        self.assertEqual(len(self.store.set("alice", "t0", False)), MAX_PINNED - 1)


class FakeBridge(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"projects": [{"id": "p1", "name": "P1", "threads": []}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def unused_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        token = root / "bridge-token"
        token.write_text("secret", encoding="ascii")
        cls.bridge = app.ApiHTTPServer(("127.0.0.1", 0), FakeBridge)
        threading.Thread(target=cls.bridge.serve_forever, daemon=True).start()
        cls.previous = app.WORKSPACES, app.Handler.pin_store, app.Handler.team_store
        app.Handler.team_store = app.TeamShareStore(root / "team-shares.sqlite3")
        app.WORKSPACES = root / "workspaces.json"
        app.WORKSPACES.write_text(json.dumps({
            "alice": {"bridge_port": cls.bridge.server_address[1], "bridge_token_file": str(token)},
            "bob": {"bridge_port": unused_port(), "bridge_token_file": str(token)},
            "carol": {}, "erin": {},
            "gina": {"machines": [
                {"id": "217", "bridge_port": cls.bridge.server_address[1], "bridge_token_file": str(token)},
                {"id": "218", "label": "GPU", "bridge_port": unused_port(), "bridge_token_file": str(token)}]}}))
        app.Handler.pin_store = PinStore(root / "pinned-threads")
        cls.server = app.ApiHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.server, cls.bridge):
            server.shutdown()
            server.server_close()
        app.WORKSPACES, app.Handler.pin_store, app.Handler.team_store = cls.previous
        cls.tmp.cleanup()

    def request(self, path, method="GET", body=None, user="alice", **headers):
        if user is not None:
            headers["X-WorkAnywhere-User"] = user
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        result = response.status, json.loads(response.read() or b"null")
        conn.close()
        return result

    def pin(self, payload, user="alice", path="/api/codex/pin", **headers):
        headers = {"Origin": app.ALLOWED_ORIGIN, "Content-Type": "application/json", **headers}
        body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        return self.request(path, "POST", body, user, **headers)

    def test_project_listing_carries_pins_even_when_offline(self):
        app.Handler.pin_store.set("bob", "11111111-1111-4111-8111-111111111111", True)
        status, data = self.request("/api/codex/projects")
        self.assertEqual(status, 200)
        self.assertEqual(data["pinned_threads"], [])
        status, data = self.request("/api/codex/projects", user="bob")
        self.assertEqual(status, 503)
        self.assertEqual(data["pinned_threads"], ["11111111-1111-4111-8111-111111111111"])
        status, data = self.request("/api/codex/projects", user="carol")
        self.assertEqual(status, 503)
        self.assertEqual(data["pinned_threads"], [])

    def test_pin_and_unpin(self):
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, user="erin"),
                         (200, {"pinned_threads": ["t1"]}))
        self.assertEqual(self.pin({"thread": "x" * 512, "pinned": True}, user="erin"),
                         (200, {"pinned_threads": ["t1", "x" * 512]}))
        self.assertEqual(self.pin({"thread": "t1", "pinned": False}, user="erin",
                                  **{"Content-Type": "application/json; charset=utf-8"}),
                         (200, {"pinned_threads": ["x" * 512]}))
        status, _ = self.request("/api/codex/pin", "POST", json.dumps({"thread": "t2", "pinned": True}),
                                 "erin", **{"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        self.assertEqual(self.request("/api/codex/projects", user="erin")[1]["pinned_threads"],
                         ["x" * 512, "t2"])

    def test_rejects_invalid_requests(self):
        for payload in ("{", "[]", '"t1"', {}, {"thread": "", "pinned": True}, {"thread": "   ", "pinned": True},
                        {"thread": "x" * 513, "pinned": True}, {"thread": 1, "pinned": True},
                        {"thread": "t1"}, {"thread": "t1", "pinned": 1},
                        {"thread": "t1", "pinned": "true"}, {"thread": "t1", "pinned": True, "pad": "x" * 2048}):
            self.assertEqual(self.pin(payload)[0], 400, payload)
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, Origin="")[0], 403)
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, user=None)[0], 401)
        self.assertEqual(self.pin({"thread": "t1", "pinned": True}, user="mallory")[0], 401)
        self.assertEqual(app.Handler.pin_store.get("alice"), [])

    def test_pin_is_per_login_on_every_machine(self):
        machines = [{"id": "217", "label": "217"}, {"id": "218", "label": "GPU"}]
        self.assertEqual(self.pin({"thread": "218:t-gpu", "pinned": True}, user="gina",
                                  path="/api/codex/pin?machine=218"),
                         (200, {"pinned_threads": ["218:t-gpu"]}))
        self.assertEqual(self.pin({"thread": "t-main", "pinned": True}, user="gina",
                                  path="/api/codex/pin?machine=217"),
                         (200, {"pinned_threads": ["218:t-gpu", "t-main"]}))
        status, data = self.request("/api/codex/projects?machine=217", user="gina")
        self.assertEqual((status, data["machines"], data["machine"]), (200, machines, "217"))
        self.assertEqual(data["pinned_threads"], ["218:t-gpu", "t-main"])
        status, data = self.request("/api/codex/projects?machine=218", user="gina")
        self.assertEqual((status, data["machines"], data["machine"]), (503, machines, "218"))
        self.assertEqual(data["pinned_threads"], ["218:t-gpu", "t-main"])
        self.assertEqual(self.pin({"thread": "z", "pinned": True}, user="gina",
                                  path="/api/codex/pin?machine=219"),
                         (404, {"error": "没有这台机器", "machines": machines}))
        self.assertEqual(app.Handler.pin_store.get("gina"), ["218:t-gpu", "t-main"])

    def test_too_many_pinned_threads(self):
        store = app.Handler.pin_store
        store.set("dave", "t0", True)
        store.path("dave").write_text(json.dumps({"pinned_threads": [f"t{n}" for n in range(MAX_PINNED)]}))
        workspaces = json.loads(app.WORKSPACES.read_text())
        app.WORKSPACES.write_text(json.dumps({**workspaces, "dave": {}}))
        try:
            self.assertEqual(self.pin({"thread": "new", "pinned": True}, user="dave"),
                             (409, {"error": "置顶的会话太多"}))
            self.assertEqual(self.pin({"thread": "t5", "pinned": True}, user="dave")[0], 200)
            self.assertEqual(self.pin({"thread": "t5", "pinned": False}, user="dave")[0], 200)
            self.assertEqual(self.pin({"thread": "new", "pinned": True}, user="dave")[0], 200)
        finally:
            app.WORKSPACES.write_text(json.dumps(workspaces))


if __name__ == "__main__":
    unittest.main()
