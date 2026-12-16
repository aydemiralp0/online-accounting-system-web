"""Comprehensive integration tests for Authentication, Static Routes, and Transactions CRUD APIs."""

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


class AuthAndTransactionsTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        schema_path = ROOT_DIR / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Varsayılan İşletme",))
            self.biz_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("mevcut_user", hash_password("sifre1234"), self.biz_id),
            )
            server.starter_categories(conn, self.biz_id)
            conn.commit()
        finally:
            conn.close()

        server.app.config["TESTING"] = True
        server.clear_rate_limits()
        self.client = server.app.test_client()

    def tearDown(self):
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except OSError:
            pass

    def test_page_redirects_and_static_assets(self):
        """Oturumsuz ana sayfa /giris'e yönlendirmeli, oturumlu iken index.html dönmeli."""
        # Oturumsuz '/' -> '/giris' yönlendirmesi (302)
        res_home = self.client.get("/")
        self.assertEqual(res_home.status_code, 302)
        self.assertIn("/giris", res_home.headers.get("Location", ""))

        # Oturumsuz '/giris' -> 200 OK
        res_login_page = self.client.get("/giris")
        self.assertEqual(res_login_page.status_code, 200)
        res_login_page.close()

        # Statik dosyalar (styles.css, app.js) -> 200 OK
        res_css = self.client.get("/styles.css")
        self.assertEqual(res_css.status_code, 200)
        res_css.close()

        res_js = self.client.get("/app.js")
        self.assertEqual(res_js.status_code, 200)
        res_js.close()

        # Yerel Chart.js kütüphanesi -> 200 OK
        res_chart = self.client.get("/vendor/chart.umd.js")
        self.assertEqual(res_chart.status_code, 200)
        self.assertIn(b"Chart.js", res_chart.data[:200])
        res_chart.close()

    def test_register_success_and_auto_session(self):
        """Yeni kullanıcı kaydı işletme ve kategorileri oluşturmalı ve otomatik oturum açmalı."""
        res = self.client.post("/api/auth/register", json={
            "username": "yeni_esnaf_01",
            "password": "guclusifre123"
        })
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["username"], "yeni_esnaf_01")

        # Kayıt sonrası otomatik oturum açıldığı için /api/transactions 200 dönmeli
        tx_res = self.client.get("/api/transactions")
        self.assertEqual(tx_res.status_code, 200)
        self.assertEqual(tx_res.get_json(), [])

    def test_register_validation_and_duplicate_conflict(self):
        """Geçersiz kullanıcı adı/şifre 400, mükerrer kullanıcı adı 409 dönmeli."""
        # 1. Geçersiz karakter içeren kullanıcı adı
        res1 = self.client.post("/api/auth/register", json={"username": "hatali kullanici!", "password": "password123"})
        self.assertEqual(res1.status_code, 400)

        # 2. Kısa şifre (< 8 karakter)
        res2 = self.client.post("/api/auth/register", json={"username": "gecerli_isim", "password": "123"})
        self.assertEqual(res2.status_code, 400)

        # 3. Zaten var olan kullanıcı adı (büyük/küçük harf duyarsız)
        res3 = self.client.post("/api/auth/register", json={"username": "MEVCUT_USER", "password": "sifre1234"})
        self.assertEqual(res3.status_code, 409)

    def test_login_and_logout_flow(self):
        """Giriş, hatalı şifre reddi ve çıkış (logout) akışı doğru çalışmalı."""
        # Hatalı şifre -> 401
        bad_login = self.client.post("/api/auth/login", json={"username": "mevcut_user", "password": "yanlis"})
        self.assertEqual(bad_login.status_code, 401)

        # Doğru giriş -> 200
        good_login = self.client.post("/api/auth/login", json={"username": "mevcut_user", "password": "sifre1234"})
        self.assertEqual(good_login.status_code, 200)
        self.assertEqual(good_login.get_json()["username"], "mevcut_user")

        # Çıkış -> 200 ve sonrasında korunan uç 401 dönmeli
        logout_res = self.client.post("/api/auth/logout")
        self.assertEqual(logout_res.status_code, 200)
        self.assertEqual(self.client.get("/api/transactions").status_code, 401)

    def test_transactions_crud_and_validations(self):
        """Gelir/gider ekleme, listeleme, güncelleme, silme ve doğrulama kontrolleri."""
        self.client.post("/api/auth/login", json={"username": "mevcut_user", "password": "sifre1234"})

        # 1. Yeni gelir ekle
        create_res = self.client.post("/api/transactions", json={
            "type": "income",
            "cents": 350000,
            "date": "2026-11-05",
            "category": "Hizmet geliri",
            "description": "Danışmanlık ücreti"
        })
        self.assertEqual(create_res.status_code, 201)
        tx = create_res.get_json()
        tx_id = tx["id"]
        self.assertEqual(tx["cents"], 350000)

        # 2. Doğrulama hataları (Negatif tutar, yanlış tarih, olmayan kategori)
        self.assertEqual(self.client.post("/api/transactions", json={
            "type": "income", "cents": -100, "date": "2026-11-05",
            "category": "Hizmet geliri", "description": "Negatif"
        }).status_code, 400)

        self.assertEqual(self.client.post("/api/transactions", json={
            "type": "income", "cents": 1000, "date": "2026-13-45",
            "category": "Hizmet geliri", "description": "Yanlış tarih"
        }).status_code, 400)

        self.assertEqual(self.client.post("/api/transactions", json={
            "type": "income", "cents": 1000, "date": "2026-11-05",
            "category": "Olmayan Kategori", "description": "Kategori hatası"
        }).status_code, 400)

        # 3. Güncelleme (PUT)
        upd_res = self.client.put(f"/api/transactions/{tx_id}", json={
            "type": "expense",
            "cents": 120000,
            "date": "2026-11-06",
            "category": "Kira",
            "description": "Güncellenmiş kira ödemesi"
        })
        self.assertEqual(upd_res.status_code, 200)
        self.assertEqual(upd_res.get_json()["type"], "expense")
        self.assertEqual(upd_res.get_json()["cents"], 120000)

        # 4. Silme (DELETE)
        del_res = self.client.delete(f"/api/transactions/{tx_id}")
        self.assertEqual(del_res.status_code, 204)
        self.assertEqual(self.client.delete(f"/api/transactions/{tx_id}").status_code, 404)

    def test_transactions_import_and_isolation(self):
        """Eski localStorage içe aktarma ve işletmeler arası işlem izolasyonu."""
        self.client.post("/api/auth/login", json={"username": "mevcut_user", "password": "sifre1234"})

        # Boş veritabanına toplu aktarım -> 201
        legacy_list = [
            {"type": "income", "cents": 50000, "date": "2026-10-01", "category": "Ürün satışı", "description": "Eski kayıt 1"},
            {"type": "expense", "cents": 20000, "date": "2026-10-02", "category": "Ulaşım", "description": "Eski kayıt 2"},
        ]
        imp_res = self.client.post("/api/transactions/import", json=legacy_list)
        self.assertEqual(imp_res.status_code, 201)
        self.assertEqual(imp_res.get_json()["imported"], 2)

        # Veritabanı artık dolu olduğu için ikinci içe aktarma 409 dönmeli
        imp_again = self.client.post("/api/transactions/import", json=legacy_list)
        self.assertEqual(imp_again.status_code, 409)

        # İkinci bir kullanıcı kaydolduğunda birinci kullanıcının işlemlerini görmemeli
        self.client.post("/api/auth/register", json={"username": "ikinci_isletme", "password": "sifre12345"})
        list_res = self.client.get("/api/transactions")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.get_json()), 0)

    def test_transactions_import_is_all_or_nothing(self):
        """Listede geçersiz kayıt varsa hiçbir kayıt eklenmemeli; dizi olmayan gövde reddedilmeli."""
        self.client.post("/api/auth/login", json={"username": "mevcut_user", "password": "sifre1234"})
        mixed = [
            {"type": "income", "cents": 50000, "date": "2026-10-01", "category": "Ürün satışı", "description": "Geçerli"},
            {"type": "income", "cents": -5, "date": "2026-10-02", "category": "Ürün satışı", "description": "Geçersiz tutar"},
        ]
        self.assertEqual(self.client.post("/api/transactions/import", json=mixed).status_code, 400)
        self.assertEqual(self.client.get("/api/transactions").get_json(), [])
        self.assertEqual(self.client.post("/api/transactions/import", json={"type": "income"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
