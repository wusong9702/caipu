#!/usr/bin/env python3
"""Integration tests for Fang Dong Shi Dan (standard library only)."""
import http.cookiejar
import importlib.util
import json
import os
import secrets
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "app" / "server.py"
INITIAL_PASSWORD = "initial-pass-123"


class Client:
    def __init__(self, base_url):
        self.base_url = base_url
        self.cookie = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie)
        )
        self.csrf = ""
        self.last_headers = {}

    def request(self, method, path, body=None, extra_headers=None, use_csrf=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = dict(extra_headers or {})
        if data is not None:
            headers["Content-Type"] = "application/json"
        if method != "GET" and use_csrf and self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8")
                self.last_headers = dict(resp.headers)
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            self.last_headers = dict(exc.headers)
            return exc.code, json.loads(raw) if raw else {}

    def login(self, username="admin", password=INITIAL_PASSWORD):
        status, body = self.request(
            "POST", "/api/login", {"username": username, "password": password}
        )
        if status == 200:
            self.csrf = body["csrf_token"]
        return status, body


def start_server(tempdir, password=INITIAL_PASSWORD):
    os.environ["DATA_DIR"] = str(tempdir)
    os.environ["ADMIN_PASSWORD"] = password
    os.environ["TRUST_PROXY"] = "false"
    os.environ["SECURE_COOKIE"] = "false"
    spec = importlib.util.spec_from_file_location("fangdong_server_test", SERVER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.init_db()
    server = module.ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = "http://127.0.0.1:%d" % server.server_address[1]
    return module, server, thread, base_url


class ServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.module, cls.server, cls.thread, cls.base_url = start_server(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()
        os.environ.pop("ADMIN_PASSWORD", None)

    def client(self):
        return Client(self.base_url)


class TestBootstrapAndSecurity(ServerTestCase):
    def test_01_health_and_public_seed(self):
        status, body = self.client().request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["recipes"], 85)
        self.assertEqual(body["materials"], 108)

        status, body = self.client().request("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertIsNone(body["user"])
        self.assertEqual(len(body["recipes"]), 85)
        self.assertEqual(len(body["materials"]), 108)
        self.assertEqual(body["pantry"], [])
        self.assertEqual(body["favorites"], [])
        self.assertEqual(body["mealplan"], [])

    def test_02_force_password_change_and_csrf(self):
        c = self.client()
        status, _ = c.login()
        self.assertEqual(status, 200)
        status, body = c.request("GET", "/api/bootstrap")
        self.assertTrue(body["user"]["must_change_password"])

        # 首次改密前，写操作被拒绝
        status, _ = c.request("POST", "/api/favorites", {"recipe_id": "C001"})
        self.assertEqual(status, 403)
        status, _ = c.request("POST", "/api/change-password",
                              {"old_password": "wrong", "new_password": "new-pass-456"})
        self.assertEqual(status, 400)
        status, _ = c.request("POST", "/api/change-password",
                              {"old_password": INITIAL_PASSWORD, "new_password": "new-pass-456"})
        self.assertEqual(status, 200)
        status, body = c.request("GET", "/api/bootstrap")
        self.assertFalse(body["user"]["must_change_password"])

        # CSRF 校验
        _, boot = c.request("GET", "/api/bootstrap")
        recipe_id = boot["recipes"][0]["id"]
        status, _ = c.request("POST", "/api/favorites", {"recipe_id": recipe_id},
                              extra_headers={"X-CSRF-Token": ""}, use_csrf=False)
        self.assertEqual(status, 403)
        status, body = c.request("POST", "/api/favorites", {"recipe_id": recipe_id})
        self.assertEqual(status, 200)
        self.assertTrue(body["favorited"])

    def test_03_user_data_isolation(self):
        admin = self.client()
        self.assertEqual(admin.login(password="new-pass-456")[0], 200)

        # 直接创建第二个已激活用户，避免与首次改密流程耦合
        with self.module.db() as conn:
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO users(username,password_hash,salt,created_at,must_change_password) VALUES(?,?,?,?,0)",
                ("alice", self.module.hash_password("alice-pass-123", salt), salt, self.module.now()),
            )
        alice = self.client()
        self.assertEqual(alice.login("alice", "alice-pass-123")[0], 200)

        # admin 创建私有菜谱、私有食材、库存、评价与改良
        status, priv = admin.request("POST", "/api/recipes", {
            "name": "秘密红烧肉", "ingredients": [{"group": "主料", "items": [{"name": "五花肉", "qty": 500, "unit": "克"}]}],
            "steps": [{"t": "炖煮", "d": "小火 40 分钟"}], "visibility": "private",
        })
        self.assertEqual(status, 200)
        status, pub = admin.request("POST", "/api/recipes", {
            "name": "公开番茄炒蛋", "ingredients": [], "steps": [], "visibility": "public",
        })
        self.assertEqual(status, 200)
        status, mat = admin.request("POST", "/api/materials", {"name": "私藏酱料", "visibility": "private"})
        self.assertEqual(status, 200)
        status, _ = admin.request("POST", "/api/pantry", {"name": "私藏酱料", "qty": 1, "unit": "瓶"})
        self.assertEqual(status, 200)
        status, _ = admin.request("POST", "/api/feedback", {
            "recipe_id": priv["id"], "rating": "up", "note": "只给自己看", "visibility": "private",
        })
        self.assertEqual(status, 200)
        status, _ = admin.request("POST", "/api/improvements", {
            "recipe_id": priv["id"], "title": "少盐版", "visibility": "private",
        })
        self.assertEqual(status, 200)

        _, admin_boot = admin.request("GET", "/api/bootstrap")
        _, alice_boot = alice.request("GET", "/api/bootstrap")
        admin_ids = {r["id"] for r in admin_boot["recipes"]}
        alice_ids = {r["id"] for r in alice_boot["recipes"]}
        self.assertIn(priv["id"], admin_ids)
        self.assertNotIn(priv["id"], alice_ids)
        self.assertIn(pub["id"], alice_ids)
        self.assertNotIn(mat["id"], {m["id"] for m in alice_boot["materials"]})
        self.assertEqual(alice_boot["pantry"], [])
        self.assertEqual(alice_boot["feedback"], [])
        self.assertEqual(alice_boot["improvements"], [])

        # 跨账号操作被拒绝
        admin_pantry_id = admin_boot["pantry"][0]["id"]
        before_count = len(admin_boot["pantry"])
        status, _ = alice.request("DELETE", "/api/pantry/%d" % admin_pantry_id)
        self.assertEqual(status, 200)
        _, admin_boot_after = admin.request("GET", "/api/bootstrap")
        self.assertEqual(len(admin_boot_after["pantry"]), before_count)  # 删除未生效

        status, _ = alice.request("POST", "/api/favorites", {"recipe_id": priv["id"]})
        self.assertEqual(status, 404)
        status, _ = alice.request("POST", "/api/feedback",
                                  {"recipe_id": priv["id"], "rating": "up"})
        self.assertEqual(status, 404)

        # 导出只包含当前账号可见数据
        status, export = admin.request("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertEqual(export["scope"], "current-user")
        self.assertIn(priv["id"], {r["id"] for r in export["data"]["recipes"]})
        self.assertEqual(len(export["data"]["pantry"]), before_count)
        status, alice_export = alice.request("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertEqual(alice_export["data"]["pantry"], [])
        self.assertEqual(alice_export["data"]["feedback"], [])


class TestLoginRateLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.module, cls.server, cls.thread, cls.base_url = start_server(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()
        os.environ.pop("ADMIN_PASSWORD", None)

    def test_login_lockout(self):
        c = Client(self.base_url)
        for _ in range(5):
            status, _ = c.login(password="wrong-password")
            self.assertEqual(status, 401)
        status, body = c.login(password="wrong-password")
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", c.last_headers)
        self.assertGreater(int(c.last_headers["Retry-After"]), 0)

        # 锁定期内即使密码正确也拒绝
        status, _ = c.login()
        self.assertEqual(status, 429)

        # 解锁后登录恢复正常
        with self.module.db() as conn:
            conn.execute("DELETE FROM login_attempts")
        status, _ = c.login()
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
