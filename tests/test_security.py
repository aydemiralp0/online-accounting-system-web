"""Automated security tests for Rate Limiting, Session Cookie Flags, and HTTP Security Headers."""

import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.init_db import hash_password
import server


class SecurityHardeningTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        schema_path = ROOT_DIR / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Güvenlik Test İşletmesi",))
            self.biz_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("sec_user", hash_password("dogru_sifre_123"), self.biz_id),
            )
            server.starter_categories(conn, self.biz_id)
            conn.commit()
        finally:
            conn.close()

        server.app.config["TESTING"] = True
        server.clear_rate_limits()
        self.client = server.app.test_client()

    def tearDown(self):
        server.clear_rate_limits()
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except OSError:
            pass

    def test_security_headers_and_session_cookie_flags(self):
        """Yanıt başlıkları ve oturum çerezi (HttpOnly, SameSite=Lax) güvenli olmalı."""
        self.assertTrue(server.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(server.app.config["SESSION_COOKIE_SAMESITE"], "Lax")

        res = self.client.post("/api/auth/login", json={"username": "sec_user", "password": "dogru_sifre_123"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(res.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")

        cookie_header = res.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("SameSite=Lax", cookie_header)

    def test_login_rate_limiting_blocks_brute_force(self):
        """Arka arkaya yapılan çok sayıda giriş denemesinde 429 Too Many Requests dönmeli."""
        max_attempts = server.AUTH_RATE_LIMIT_MAX_ATTEMPTS
        for _ in range(max_attempts):
            r = self.client.post("/api/auth/login", json={"username": "sec_user", "password": "yanlis"})
            self.assertEqual(r.status_code, 401)

        # Limit aşıldığında (11. deneme) doğru şifre bile olsa 429 dönmeli
        blocked_res = self.client.post("/api/auth/login", json={"username": "sec_user", "password": "dogru_sifre_123"})
        self.assertEqual(blocked_res.status_code, 429)
        self.assertIn("Retry-After", blocked_res.headers)
        self.assertIn("Çok fazla deneme", blocked_res.get_json().get("error", ""))


if __name__ == "__main__":
    unittest.main()
