import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from web_sessions import COOKIE_NAME, SessionStore


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.previous_workspaces = app.WORKSPACES
        cls.previous_store = app.Handler.session_store
        app.WORKSPACES = Path(cls.tmp.name) / "workspaces.json"
        app.WORKSPACES.write_text(json.dumps({"alice": {}, "bob": {}}))
        app.Handler.session_store = SessionStore(Path(cls.tmp.name) / "sessions.sqlite3")
        cls.server = app.ApiHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        app.WORKSPACES = cls.previous_workspaces
        app.Handler.session_store = cls.previous_store
        cls.tmp.cleanup()

    def request(self, path, method="GET", payload=None, **headers):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        body = json.dumps(payload) if payload is not None else None
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        conn.close()
        return result

    def login(self, user="alice", **overrides):
        headers = {"Origin": app.ALLOWED_ORIGIN, "Content-Type": "application/json",
                   "X-WorkAnywhere-User": user, "X-WorkAnywhere-Login": "1"}
        headers.update(overrides)
        return self.request("/api/auth/login", "POST", {"remember": True}, **headers)

    def test_proxy_identity_origin_and_workspace_are_required(self):
        for headers in ({"Origin": "https://evil.example"}, {"Origin": ""},
                        {"X-WorkAnywhere-User": "missing"}, {"X-WorkAnywhere-Login": ""}):
            status, response, _ = self.login(**headers)
            self.assertEqual(status, 403)
            self.assertNotIn("Set-Cookie", response)

    def test_session_rotation_logout_and_removed_accounts(self):
        status, headers, _ = self.login()
        self.assertEqual(status, 200)
        old_cookie = headers["Set-Cookie"].split(";")[0]
        status, headers, _ = self.login(Cookie=old_cookie)
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertNotEqual(cookie, old_cookie)
        self.assertEqual(self.request("/api/auth/verify", Cookie=old_cookie)[0], 401)
        status, headers, _ = self.request("/api/auth/verify", Cookie=cookie,
                                         **{"X-WorkAnywhere-User": "bob"})
        self.assertEqual(status, 204)
        self.assertEqual(headers["X-WorkAnywhere-User"], "alice")
        # An origin from another site cannot revoke a session.
        self.assertEqual(self.request("/api/auth/logout", "POST", {}, Cookie=cookie,
                                      Origin="https://evil.example",
                                      **{"Content-Type": "application/json"})[0], 403)
        app.WORKSPACES.write_text(json.dumps({"bob": {}}))
        try:
            self.assertEqual(self.request("/api/auth/verify", Cookie=cookie)[0], 401)
        finally:
            app.WORKSPACES.write_text(json.dumps({"alice": {}, "bob": {}}))
        status, headers, _ = self.request("/api/auth/logout", "POST", {}, Cookie=cookie,
                                          Origin=app.ALLOWED_ORIGIN,
                                          **{"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.request("/api/auth/verify", Cookie=cookie)[0], 401)

    def test_renamed_login_keeps_workspace_and_existing_sessions(self):
        _, headers, _ = self.login()
        previous = headers["Set-Cookie"].split(";")[0]
        name = "alice@example.test"
        config = Path(self.tmp.name) / "renamed.json"
        config.write_text(json.dumps({"alice": {"login_name": name}, "bob": {}}))
        with patch.object(app, "WORKSPACES", config):
            self.assertEqual(self.login("alice")[0], 403)
            self.assertEqual(self.login("bob")[0], 200)
            status, headers, _ = self.login(name)
            self.assertEqual(status, 200)
            for cookie in (previous, headers["Set-Cookie"].split(";")[0]):
                status, headers, _ = self.request("/api/auth/verify", Cookie=cookie)
                self.assertEqual(status, 204)
                self.assertEqual(headers["X-WorkAnywhere-User"], "alice")
                _, _, body = self.request("/api/auth/session", Cookie=cookie)
                self.assertEqual(json.loads(body)["username"], name)
            for other in (name, "bob"):
                config.write_text(json.dumps({"alice": {"login_name": other},
                                              "bob": {"login_name": name}}))
                self.assertEqual(self.login(other)[0], 403)

    def test_malformed_login_does_not_mint_cookie(self):
        for payload in ({}, [], {"remember": "true"}):
            status, headers, _ = self.request("/api/auth/login", "POST", payload,
                Origin=app.ALLOWED_ORIGIN, **{"Content-Type": "application/json",
                "X-WorkAnywhere-User": "alice", "X-WorkAnywhere-Login": "1"})
            self.assertEqual(status, 400)
            self.assertNotIn("Set-Cookie", headers)

    def test_home_screen_saved_at_login_resumes_only_a_valid_cookie(self):
        _, headers, _ = self.login()
        cookie = headers["Set-Cookie"].split(";")[0]
        status, headers, _ = self.request("/login", Cookie=cookie)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        status, _, body = self.request("/login", **{"X-WorkAnywhere-User": "alice"})
        self.assertEqual(status, 200)
        self.assertIn(b'id="loginForm"', body)

    def test_personal_signup_uses_only_the_configured_site(self):
        for origin in ("", "/connect/", "//other.example", "http://example.com", "https://example.com/path",
                       'https://example.com"><script>', "https://example.com:65536"):
            with patch.dict(os.environ, WORKANYWHERE_CONNECT_ORIGIN=origin):
                status, _, body = self.request("/login")
                self.assertEqual(status, 200)
                self.assertNotIn(b'<nav class="personal"', body)
        with patch.dict(os.environ, WORKANYWHERE_CONNECT_ORIGIN="/connect"):
            status, _, body = self.request("/login")
            self.assertEqual(status, 200)
            self.assertIn('href="/register">创建账户'.encode(), body)
            self.assertIn('href="/connect/login">个人账户登录'.encode(), body)
            self.assertIn(b'id="loginForm"', body)
        with patch.dict(os.environ, WORKANYWHERE_CONNECT_ORIGIN="https://work.example.com"):
            status, _, body = self.request("/login", Host="other.example.com")
            self.assertEqual(status, 200)
            self.assertIn(b'id="loginForm"', body)
            self.assertIn('href="https://work.example.com/register">创建账户'.encode(), body)
            self.assertIn(b'href="https://work.example.com/login"', body)
            self.assertEqual(self.login(user="private@example.com")[0], 403)


if __name__ == "__main__":
    unittest.main()
