#!/usr/bin/env python3
""" Fang Dong Shi Dan - self-hosted family recipe workbook. """
import csv
import hashlib
from contextlib import contextmanager
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, date
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
SEED_DIR = APP_DIR / "seed"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(APP_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "fangdong.db"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8573"))
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
SECURE_COOKIE = os.environ.get("SECURE_COOKIE", "false").lower() == "true"
TRUST_PROXY = os.environ.get("TRUST_PROXY", "false").lower() == "true"
SESSION_DAYS = 30
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LOCK_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
IP_MAX_FAILURES = 20
INITIAL_PASSWORD = None


def initial_admin_password():
    configured = os.environ.get("ADMIN_PASSWORD")
    if configured:
        if len(configured) < 8:
            raise ValueError("ADMIN_PASSWORD 至少需要 8 位")
        return configured, False
    return secrets.token_urlsafe(9), True


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return date.today().isoformat()


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db():
    """Transaction context that always closes the SQLite connection."""
    conn = get_db()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def add_column_if_missing(conn, table, column, definition):
    columns = {row[1] for row in conn.execute("PRAGMA table_info(" + table + ")")}
    if column not in columns:
        conn.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition)


def migrate_db(conn):
    """Upgrade older single-user databases without deleting user data."""
    add_column_if_missing(conn, "users", "must_change_password", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "recipes", "owner_id", "INTEGER")
    add_column_if_missing(conn, "recipes", "visibility", "TEXT NOT NULL DEFAULT 'public'")
    add_column_if_missing(conn, "materials", "owner_id", "INTEGER")
    add_column_if_missing(conn, "materials", "visibility", "TEXT NOT NULL DEFAULT 'public'")
    add_column_if_missing(conn, "feedback", "visibility", "TEXT NOT NULL DEFAULT 'private'")
    add_column_if_missing(conn, "improvements", "visibility", "TEXT NOT NULL DEFAULT 'private'")
    first_user = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    if first_user:
        uid = first_user[0]
        conn.execute("UPDATE pantry SET user_id=? WHERE user_id IS NULL", (uid,))
        conn.execute("UPDATE recipes SET owner_id=?,visibility='private' WHERE id LIKE 'custom-%' AND owner_id IS NULL", (uid,))
        conn.execute("UPDATE materials SET owner_id=?,visibility='private' WHERE owner_id IS NULL AND id NOT GLOB 'M[0-9][0-9][0-9]'", (uid,))
        conn.execute("UPDATE feedback SET visibility='private' WHERE visibility IS NULL OR visibility=''")
        conn.execute("UPDATE improvements SET visibility='private' WHERE visibility IS NULL OR visibility=''")
        # 仅用于识别早期版本留下的固定弱口令账号，强制其首次改密；不再作为默认密码
        for row in conn.execute("SELECT id,password_hash,salt FROM users").fetchall():
            if hmac.compare_digest(row["password_hash"], hash_password("change-me-now", row["salt"])):
                conn.execute("UPDATE users SET must_change_password=1 WHERE id=?", (row["id"],))


def init_db():
    global INITIAL_PASSWORD
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            created_at TEXT NOT NULL,
            must_change_password INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            csrf_token TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            key TEXT PRIMARY KEY,
            failures INTEGER NOT NULL DEFAULT 0,
            window_start INTEGER NOT NULL,
            locked_until INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS recipes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            cuisine TEXT NOT NULL,
            category TEXT NOT NULL,
            meals TEXT NOT NULL DEFAULT '[]',
            scene TEXT NOT NULL DEFAULT '',
            difficulty TEXT NOT NULL DEFAULT '',
            duration TEXT NOT NULL DEFAULT '',
            servings REAL NOT NULL DEFAULT 2,
            description TEXT NOT NULL DEFAULT '',
            ingredients TEXT NOT NULL DEFAULT '[]',
            steps TEXT NOT NULL DEFAULT '[]',
            tips TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            owner_id INTEGER,
            visibility TEXT NOT NULL DEFAULT 'public'
        );
        CREATE TABLE IF NOT EXISTS materials (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            form TEXT NOT NULL DEFAULT '',
            storage TEXT NOT NULL DEFAULT '',
            staple INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            owner_id INTEGER,
            visibility TEXT NOT NULL DEFAULT 'public'
        );
        CREATE TABLE IF NOT EXISTS pantry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            material_id TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            qty REAL NOT NULL DEFAULT 0,
            unit TEXT NOT NULL DEFAULT '',
            expiry TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            recipe_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, recipe_id),
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS mealplan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            meal TEXT NOT NULL,
            recipe_id TEXT NOT NULL,
            name TEXT NOT NULL,
            servings REAL NOT NULL DEFAULT 2,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            recipe_id TEXT NOT NULL,
            recipe_name TEXT NOT NULL,
            rating TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            made_on TEXT NOT NULL,
            created_at TEXT NOT NULL,
            visibility TEXT NOT NULL DEFAULT 'private',
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS improvements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            recipe_id TEXT NOT NULL,
            recipe_name TEXT NOT NULL,
            title TEXT NOT NULL,
            ingredient_changes TEXT NOT NULL DEFAULT '',
            step_changes TEXT NOT NULL DEFAULT '',
            taste TEXT NOT NULL DEFAULT '',
            improved_on TEXT NOT NULL,
            created_at TEXT NOT NULL,
            visibility TEXT NOT NULL DEFAULT 'private',
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
        );
        """)
        migrate_db(conn)
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            password, generated = initial_admin_password()
            INITIAL_PASSWORD = password if generated else None
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO users(username,password_hash,salt,created_at,must_change_password) VALUES(?,?,?,?,1)",
                (ADMIN_USER, hash_password(password, salt), salt, now()),
            )
        seed_data(conn)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200000).hex()


def load_seed(name):
    path = SEED_DIR / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def seed_data(conn):
    first_user = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    seed_owner = first_user[0] if first_user else None
    if conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 0:
        for r in load_seed("recipes.json"):
            conn.execute(
                """INSERT INTO recipes(id,name,cuisine,category,meals,scene,difficulty,duration,servings,
                   description,ingredients,steps,tips,source,created_at,owner_id,visibility) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (r["id"], r["name"], r["cuisine"], r["category"], json.dumps(r.get("meals", []), ensure_ascii=False),
                 r.get("scene", ""), r.get("difficulty", ""), r.get("duration", ""), r.get("servings", 2),
                 r.get("description", ""), json.dumps(r.get("ingredients", []), ensure_ascii=False),
                 json.dumps(r.get("steps", []), ensure_ascii=False), r.get("tips", ""), r.get("source", ""), now(),
                 None, "public"),
            )
    if conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 0:
        for m in load_seed("materials.json"):
            conn.execute(
                "INSERT INTO materials(id,name,category,form,storage,staple,created_at,owner_id,visibility) VALUES(?,?,?,?,?,?,?,?,?)",
                (m["id"], m["name"], m.get("category", ""), m.get("form", ""), m.get("storage", ""),
                 1 if m.get("staple") else 0, now(), None, "public"),
            )
    if conn.execute("SELECT COUNT(*) FROM pantry").fetchone()[0] == 0:
        for p in load_seed("pantry.json"):
            conn.execute(
                """INSERT INTO pantry(user_id,material_id,name,category,qty,unit,expiry,note,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (seed_owner, p.get("material_id", ""), p.get("name", ""), p.get("category", ""), p.get("qty", 0),
                 p.get("unit", ""), p.get("expiry", ""), p.get("note", ""), p.get("updated_at", now())),
            )


def recipe_dict(row):
    d = dict(row)
    d["meals"] = json.loads(d.get("meals") or "[]")
    d["ingredients"] = json.loads(d.get("ingredients") or "[]")
    d["steps"] = json.loads(d.get("steps") or "[]")
    return d


def clean_text(value, limit=5000):
    return str(value or "").strip()[:limit]


def clean_visibility(value):
    return "public" if value == "public" else "private"


def accessible_recipe(conn, recipe_id, user_id=-1):
    where, args = Handler.visible_clause("r", user_id)
    return conn.execute("SELECT r.id,r.name,r.servings FROM recipes r WHERE r.id=? AND " + where,
                        (recipe_id,) + args).fetchone()


class Handler(BaseHTTPRequestHandler):
    server_version = "FangDongShiDan/1.0"

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.log_date_time_string(), fmt % args))

    def send_json(self, obj, status=200, extra_headers=None):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        if getattr(self, "_set_cookie", None):
            self.send_header("Set-Cookie", self._set_cookie)
        self.end_headers()
        self.wfile.write(payload)

    def send_bytes(self, payload, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > 2_000_000:
            raise ValueError("请求内容过大")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def session_token(self):
        raw = self.headers.get("Cookie", "")
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:
            return ""
        return cookie["fd_session"].value if "fd_session" in cookie else ""

    def current_user(self):
        token = self.session_token()
        if not token:
            return None
        with db() as conn:
            row = conn.execute(
                """SELECT u.id,u.username,u.must_change_password,s.csrf_token FROM sessions s JOIN users u ON u.id=s.user_id
                   WHERE s.token=? AND s.expires_at>?""",
                (token, int(time.time())),
            ).fetchone()
        return dict(row) if row else None

    def require_user(self):
        user = self.current_user()
        if not user:
            self.send_json({"error": "请先登录"}, 401)
            return None
        return user

    def require_csrf(self, user):
        supplied = self.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(supplied, user["csrf_token"]):
            self.send_json({"error": "登录状态已过期，请重新登录"}, 403)
            return False
        if user.get("must_change_password") and self.path != "/api/change-password":
            self.send_json({"error": "首次登录请先修改密码"}, 403)
            return False
        return True

    @staticmethod
    def visible_clause(alias="", user_id=-1, table=None):
        prefix = (alias + ".") if alias else ""
        if table == "feedback" or table == "improvements":
            return "(" + prefix + "visibility='public' OR " + prefix + "user_id=?)", (user_id,)
        return "(" + prefix + "visibility='public' OR " + prefix + "owner_id=?)", (user_id,)

    def set_session_cookie(self, token, max_age=SESSION_DAYS * 86400):
        cookie = SimpleCookie()
        cookie["fd_session"] = token
        cookie["fd_session"]["path"] = "/"
        cookie["fd_session"]["httponly"] = True
        cookie["fd_session"]["samesite"] = "Lax"
        cookie["fd_session"]["max-age"] = max_age
        if SECURE_COOKIE:
            cookie["fd_session"]["secure"] = True
        self._set_cookie = cookie.output(header="").strip()

    def clear_session_cookie(self):
        cookie = SimpleCookie()
        cookie["fd_session"] = ""
        cookie["fd_session"]["path"] = "/"
        cookie["fd_session"]["httponly"] = True
        cookie["fd_session"]["samesite"] = "Lax"
        cookie["fd_session"]["max-age"] = 0
        if SECURE_COOKIE:
            cookie["fd_session"]["secure"] = True
        self._set_cookie = cookie.output(header="").strip()

    def client_ip(self):
        if TRUST_PROXY:
            forwarded = self.headers.get("X-Forwarded-For", "")
            if forwarded:
                return forwarded.split(",")[0].strip()[:64]
        return self.client_address[0] if self.client_address else "unknown"

    @staticmethod
    def login_keys(ip, username):
        ip_hash = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:32]
        user_hash = hashlib.sha256((ip + "|" + username.lower()).encode("utf-8")).hexdigest()[:32]
        return [("ip:" + ip_hash, IP_MAX_FAILURES), ("user:" + user_hash, LOGIN_MAX_FAILURES)]

    @staticmethod
    def login_lock_seconds(conn, keys):
        now_ts = int(time.time())
        for key, _ in keys:
            row = conn.execute("SELECT locked_until FROM login_attempts WHERE key=?", (key,)).fetchone()
            if row and row["locked_until"] > now_ts:
                return max(1, row["locked_until"] - now_ts)
        return 0

    @staticmethod
    def record_login_failure(conn, keys):
        now_ts = int(time.time())
        for key, limit in keys:
            row = conn.execute(
                "SELECT failures,window_start FROM login_attempts WHERE key=?", (key,)
            ).fetchone()
            if not row or now_ts - row["window_start"] > LOGIN_WINDOW_SECONDS:
                failures, window_start = 1, now_ts
            else:
                failures, window_start = row["failures"] + 1, row["window_start"]
            locked_until = now_ts + LOGIN_LOCK_SECONDS if failures >= limit else 0
            conn.execute(
                """INSERT INTO login_attempts(key,failures,window_start,locked_until) VALUES(?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET
                   failures=excluded.failures,window_start=excluded.window_start,locked_until=excluded.locked_until""",
                (key, failures, window_start, locked_until),
            )

    @staticmethod
    def clear_login_failures(conn, keys):
        for key, _ in keys:
            conn.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        cutoff = int(time.time()) - max(LOGIN_WINDOW_SECONDS, LOGIN_LOCK_SECONDS)
        conn.execute("DELETE FROM login_attempts WHERE locked_until=? AND window_start<?", (0, cutoff))

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path.startswith("/api/"):
            try:
                self.handle_api_get(path)
            except Exception as exc:
                print("GET API error:", repr(exc))
                self.send_json({"error": "服务器内部错误"}, 500)
            return
        self.serve_static(path)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        if not path.startswith("/api/"):
            self.send_json({"error": "未找到"}, 404)
            return
        try:
            self.handle_api_post(path)
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc) or "请求格式错误"}, 400)
        except Exception as exc:
            print("POST API error:", repr(exc))
            self.send_json({"error": "服务器内部错误"}, 500)

    def do_DELETE(self):
        path = unquote(urlparse(self.path).path)
        try:
            self.handle_api_delete(path)
        except Exception as exc:
            print("DELETE API error:", repr(exc))
            self.send_json({"error": "服务器内部错误"}, 500)

    def serve_static(self, path):
        if path in ("/", "/index.html"):
            target = STATIC_DIR / "index.html"
        else:
            rel = path.lstrip("/")
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in target.parents:
                self.send_json({"error": "禁止访问"}, 403)
                return
        if not target.is_file():
            self.send_json({"error": "文件不存在"}, 404)
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self.send_bytes(target.read_bytes(), content_type)

    def handle_api_get(self, path):
        if path == "/api/health":
            with db() as conn:
                recipes = conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
                materials = conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
            self.send_json({"ok": True, "recipes": recipes, "materials": materials, "time": now()})
            return
        if path == "/api/bootstrap":
            user = self.current_user()
            uid = user["id"] if user else -1
            with db() as conn:
                recipe_where, recipe_args = self.visible_clause("r", uid)
                material_where, material_args = self.visible_clause("m", uid)
                feedback_where, feedback_args = self.visible_clause("f", uid, "feedback")
                improvement_where, improvement_args = self.visible_clause("i", uid, "improvements")
                recipes = [recipe_dict(r) for r in conn.execute(
                    "SELECT r.* FROM recipes r WHERE " + recipe_where + " ORDER BY r.cuisine,r.name", recipe_args)]
                materials = [dict(r) for r in conn.execute(
                    "SELECT m.* FROM materials m WHERE " + material_where + " ORDER BY m.category,m.name", material_args)]
                pantry = [dict(r) for r in conn.execute(
                    "SELECT * FROM pantry WHERE user_id=? ORDER BY name", (uid,)
                )] if user else []
                feedback = [dict(r) for r in conn.execute(
                    "SELECT f.* FROM feedback f WHERE " + feedback_where + " ORDER BY f.created_at DESC", feedback_args)]
                improvements = [dict(r) for r in conn.execute(
                    "SELECT i.* FROM improvements i WHERE " + improvement_where + " ORDER BY i.created_at DESC", improvement_args)]
                favorites = []
                mealplan = []
                if user:
                    favorites = [dict(r) for r in conn.execute(
                        "SELECT * FROM favorites WHERE user_id=? ORDER BY created_at DESC", (uid,)
                    )]
                    mealplan = [dict(r) for r in conn.execute(
                        "SELECT * FROM mealplan WHERE user_id=? ORDER BY date,id", (uid,)
                    )]
            for r in recipes:
                rows = [f for f in feedback if f["recipe_id"] == r["id"] and
                        (f["visibility"] == "public" or (user and f["user_id"] == uid))]
                r["feedback"] = {
                    "up": sum(1 for f in rows if f["rating"] == "up"),
                    "down": sum(1 for f in rows if f["rating"] == "down"),
                    "total": len(rows),
                }
                r["improvements"] = [
                    {k: i[k] for k in ("id", "title", "ingredient_changes", "step_changes", "taste", "improved_on", "created_at", "visibility")}
                    for i in improvements if i["recipe_id"] == r["id"]
                ]
            self.send_json({
                "recipes": recipes, "materials": materials, "pantry": pantry,
                "favorites": favorites, "mealplan": mealplan, "feedback": feedback,
                "improvements": improvements,
                "user": {"username": user["username"], "csrf_token": user["csrf_token"],
                         "must_change_password": bool(user["must_change_password"])} if user else None,
                "stats": {"recipes": len(recipes), "materials": len(materials), "pantry": len(pantry)},
            })
            return
        if path == "/api/export":
            user = self.require_user()
            if not user:
                return
            uid = user["id"]
            with db() as conn:
                rw, ra = self.visible_clause("r", uid)
                mw, ma = self.visible_clause("m", uid)
                fw, fa = self.visible_clause("f", uid, "feedback")
                iw, ia = self.visible_clause("i", uid, "improvements")
                tables = {
                    "recipes": [dict(r) for r in conn.execute("SELECT r.* FROM recipes r WHERE " + rw, ra)],
                    "materials": [dict(r) for r in conn.execute("SELECT m.* FROM materials m WHERE " + mw, ma)],
                    "pantry": [dict(r) for r in conn.execute("SELECT * FROM pantry WHERE user_id=?", (uid,))],
                    "favorites": [dict(r) for r in conn.execute("SELECT * FROM favorites WHERE user_id=?", (uid,))],
                    "mealplan": [dict(r) for r in conn.execute("SELECT * FROM mealplan WHERE user_id=?", (uid,))],
                    "feedback": [dict(r) for r in conn.execute("SELECT f.* FROM feedback f WHERE " + fw, fa)],
                    "improvements": [dict(r) for r in conn.execute("SELECT i.* FROM improvements i WHERE " + iw, ia)],
                }
            payload = json.dumps({"exported_at": now(), "scope": "current-user", "data": tables}, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=fangdong-backup.json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.send_json({"error": "接口不存在"}, 404)

    def handle_api_post(self, path):
        body = self.read_json()
        if path == "/api/login":
            username = clean_text(body.get("username"), 80)
            password = str(body.get("password") or "")
            keys = self.login_keys(self.client_ip(), username)
            with db() as conn:
                locked = self.login_lock_seconds(conn, keys)
                if locked:
                    self.send_json({"error": "登录尝试过于频繁，请稍后再试"}, 429,
                                   {"Retry-After": str(locked)})
                    return
                row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                if not row or not hmac.compare_digest(row["password_hash"], hash_password(password, row["salt"])):
                    self.record_login_failure(conn, keys)
                    self.send_json({"error": "账号或密码不正确"}, 401)
                    return
                self.clear_login_failures(conn, keys)
                token = secrets.token_urlsafe(32)
                csrf = secrets.token_urlsafe(24)
                expires = int(time.time()) + SESSION_DAYS * 86400
                conn.execute(
                    "INSERT INTO sessions(token,user_id,csrf_token,created_at,expires_at) VALUES(?,?,?,?,?)",
                    (token, row["id"], csrf, now(), expires),
                )
            self.set_session_cookie(token)
            self.send_json({"ok": True, "user": {"username": row["username"]}, "csrf_token": csrf})
            return

        user = self.require_user()
        if not user:
            return
        if not self.require_csrf(user):
            return

        if path == "/api/logout":
            with db() as conn:
                conn.execute("DELETE FROM sessions WHERE token=?", (self.session_token(),))
            self.clear_session_cookie()
            self.send_json({"ok": True})
            return

        if path == "/api/change-password":
            old_password = str(body.get("old_password") or "")
            new_password = str(body.get("new_password") or "")
            if len(new_password) < 8:
                self.send_json({"error": "新密码至少 8 位"}, 400)
                return
            with db() as conn:
                row = conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
                if not hmac.compare_digest(row["password_hash"], hash_password(old_password, row["salt"])):
                    self.send_json({"error": "原密码不正确"}, 400)
                    return
                salt = secrets.token_hex(16)
                conn.execute("UPDATE users SET password_hash=?,salt=?,must_change_password=0 WHERE id=?",
                             (hash_password(new_password, salt), salt, user["id"]))
                conn.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (user["id"], self.session_token()))
            self.send_json({"ok": True})
            return

        if path == "/api/favorites":
            recipe_id = clean_text(body.get("recipe_id"), 100)
            with db() as conn:
                if not accessible_recipe(conn, recipe_id, user["id"]):
                    self.send_json({"error": "菜谱不存在或无权访问"}, 404)
                    return
                exists = conn.execute("SELECT id FROM favorites WHERE user_id=? AND recipe_id=?",
                                      (user["id"], recipe_id)).fetchone()
                if exists:
                    conn.execute("DELETE FROM favorites WHERE id=?", (exists["id"],))
                    self.send_json({"ok": True, "favorited": False})
                else:
                    conn.execute("INSERT INTO favorites(user_id,recipe_id,created_at) VALUES(?,?,?)",
                                 (user["id"], recipe_id, now()))
                    self.send_json({"ok": True, "favorited": True})
            return

        if path == "/api/mealplan":
            recipe_id = clean_text(body.get("recipe_id"), 100)
            made_on = clean_text(body.get("date"), 10) or today()
            meal = clean_text(body.get("meal"), 20)
            if meal not in ("早餐", "午餐", "晚餐", "加餐"):
                self.send_json({"error": "餐次不正确"}, 400)
                return
            with db() as conn:
                recipe = accessible_recipe(conn, recipe_id, user["id"])
                if not recipe:
                    self.send_json({"error": "菜谱不存在或无权访问"}, 404)
                    return
                conn.execute(
                    """INSERT INTO mealplan(user_id,date,meal,recipe_id,name,servings,note,created_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (user["id"], made_on, meal, recipe_id, recipe["name"], float(body.get("servings") or recipe["servings"]),
                     clean_text(body.get("note"), 500), now()),
                )
            self.send_json({"ok": True})
            return

        if path == "/api/pantry":
            name = clean_text(body.get("name"), 100)
            if not name:
                self.send_json({"error": "请填写食材名称"}, 400)
                return
            with db() as conn:
                conn.execute(
                    """INSERT INTO pantry(user_id,material_id,name,category,qty,unit,expiry,note,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (user["id"], clean_text(body.get("material_id"), 100), name, clean_text(body.get("category"), 50),
                     float(body.get("qty") or 0), clean_text(body.get("unit"), 20), clean_text(body.get("expiry"), 10),
                     clean_text(body.get("note"), 500), now()),
                )
            self.send_json({"ok": True})
            return

        if path == "/api/feedback":
            recipe_id = clean_text(body.get("recipe_id"), 100)
            rating = clean_text(body.get("rating"), 10)
            if rating not in ("up", "down"):
                self.send_json({"error": "评价类型不正确"}, 400)
                return
            with db() as conn:
                recipe = accessible_recipe(conn, recipe_id, user["id"])
                if not recipe:
                    self.send_json({"error": "菜谱不存在或无权访问"}, 404)
                    return
                conn.execute(
                    """INSERT INTO feedback(user_id,recipe_id,recipe_name,rating,note,made_on,created_at,visibility)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (user["id"], recipe_id, recipe["name"], rating, clean_text(body.get("note"), 1000),
                     clean_text(body.get("made_on"), 10) or today(), now(), clean_visibility(body.get("visibility"))),
                )
            self.send_json({"ok": True})
            return

        if path == "/api/improvements":
            recipe_id = clean_text(body.get("recipe_id"), 100)
            title = clean_text(body.get("title"), 200)
            if not title:
                self.send_json({"error": "请填写改良标题"}, 400)
                return
            with db() as conn:
                recipe = accessible_recipe(conn, recipe_id, user["id"])
                if not recipe:
                    self.send_json({"error": "菜谱不存在或无权访问"}, 404)
                    return
                conn.execute(
                    """INSERT INTO improvements(user_id,recipe_id,recipe_name,title,ingredient_changes,
                       step_changes,taste,improved_on,created_at,visibility) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (user["id"], recipe_id, recipe["name"], title, clean_text(body.get("ingredient_changes"), 2000),
                     clean_text(body.get("step_changes"), 2000), clean_text(body.get("taste"), 1000),
                     clean_text(body.get("improved_on"), 10) or today(), now(), clean_visibility(body.get("visibility"))),
                )
            self.send_json({"ok": True})
            return

        if path == "/api/recipes":
            name = clean_text(body.get("name"), 100)
            if not name:
                self.send_json({"error": "请填写菜名"}, 400)
                return
            ingredients = body.get("ingredients") or []
            steps = body.get("steps") or []
            if not isinstance(ingredients, list) or not isinstance(steps, list):
                self.send_json({"error": "食材和步骤格式不正确"}, 400)
                return
            recipe_id = "custom-" + secrets.token_hex(6)
            with db() as conn:
                conn.execute(
                    """INSERT INTO recipes(id,name,cuisine,category,meals,scene,difficulty,duration,servings,
                       description,ingredients,steps,tips,source,created_at,owner_id,visibility)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (recipe_id, name, clean_text(body.get("cuisine"), 30) or "家常", clean_text(body.get("category"), 30) or "荤菜",
                     json.dumps(body.get("meals") or ["午餐", "晚餐"], ensure_ascii=False), clean_text(body.get("scene"), 100),
                     clean_text(body.get("difficulty"), 30) or "新手友好", clean_text(body.get("duration"), 50) or "30 分钟",
                     float(body.get("servings") or 2), clean_text(body.get("description"), 1000),
                     json.dumps(ingredients, ensure_ascii=False), json.dumps(steps, ensure_ascii=False),
                     clean_text(body.get("tips"), 1000), "自定义", now(), user["id"], clean_visibility(body.get("visibility"))),
                )
            self.send_json({"ok": True, "id": recipe_id})
            return

        if path == "/api/materials":
            name = clean_text(body.get("name"), 100)
            if not name:
                self.send_json({"error": "请填写食材名称"}, 400)
                return
            material_id = "M" + secrets.token_hex(4).upper()
            with db() as conn:
                conn.execute(
                "INSERT INTO materials(id,name,category,form,storage,staple,created_at,owner_id,visibility) VALUES(?,?,?,?,?,?,?,?,?)",
                (material_id, name, clean_text(body.get("category"), 50), clean_text(body.get("form"), 100),
                 clean_text(body.get("storage"), 500), 1 if body.get("staple") else 0, now(), user["id"],
                 clean_visibility(body.get("visibility"))),
                )
            self.send_json({"ok": True, "id": material_id})
            return

        self.send_json({"error": "接口不存在"}, 404)

    def handle_api_delete(self, path):
        user = self.require_user()
        if not user:
            return
        if not self.require_csrf(user):
            return
        parts = path.strip("/").split("/")
        with db() as conn:
            if len(parts) == 3 and parts[1] == "favorites":
                conn.execute("DELETE FROM favorites WHERE user_id=? AND recipe_id=?", (user["id"], parts[2]))
            elif len(parts) == 3 and parts[1] == "mealplan":
                conn.execute("DELETE FROM mealplan WHERE user_id=? AND id=?", (user["id"], int(parts[2])))
            elif len(parts) == 3 and parts[1] == "pantry":
                conn.execute("DELETE FROM pantry WHERE id=? AND user_id=?", (int(parts[2]), user["id"]))
            elif len(parts) == 3 and parts[1] in ("feedback", "improvements"):
                table = "feedback" if parts[1] == "feedback" else "improvements"
                conn.execute("DELETE FROM " + table + " WHERE id=? AND user_id=?", (int(parts[2]), user["id"]))
            else:
                self.send_json({"error": "接口不存在"}, 404)
                return
        self.send_json({"ok": True})


def main():
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("Fang Dong Shi Dan listening on %s:%s" % (HOST, PORT))
    print("Database:", DB_PATH)
    if INITIAL_PASSWORD:
        print("首次管理员账号: %s" % ADMIN_USER)
        print("首次初始密码: %s" % INITIAL_PASSWORD)
        print("请登录后立即修改密码；该密码只在本次启动日志中显示。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
