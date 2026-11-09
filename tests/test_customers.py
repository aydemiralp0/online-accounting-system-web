"""Automated unit and integration tests for the Customer CRUD API."""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import server
from database.init_db import hash_password


class CustomerApiTestCase(unittest.TestCase):
    def setUp(self):
        # 1. İzole geçici veritabanı oluştur
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        # 2. Şemayı yükle
        schema_path = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            # 1. İşletme ve kullanıcı ekle
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Test İşletmesi 1",))
            self.biz1_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("user1", hash_password("pass1234"), self.biz1_id),
            )
            # 2. Farklı bir işletme ekle (veri izolasyonu testi için)
            cur2 = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Test İşletmesi 2",))
            self.biz2_id = cur2.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("user2", hash_password("pass1234"), self.biz2_id),
            )
            conn.commit()
        finally:
            conn.close()

        # 3. Flask test client'ı hazırla
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()

    def tearDown(self):
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except OSError:
            pass

    def login(self, business_id):
        with self.client.session_transaction() as sess:
            sess["business_id"] = business_id
            sess["username"] = f"user_{business_id}"

    def test_unauthorized_access(self):
        """Oturum açmamış kullanıcılar müşteri listesine veya eklemeye erişemez (401 dönmeli)."""
        res_get = self.client.get("/api/customers")
        self.assertEqual(res_get.status_code, 401)

        res_post = self.client.post("/api/customers", json={"name": "Korsan Müşteri"})
        self.assertEqual(res_post.status_code, 401)

    def test_create_customer_success(self):
        """Geçerli müşteri oluşturma testi (201 Created dönmeli)."""
        self.login(self.biz1_id)
        payload = {
            "name": "Atlas Bilişim Ltd.",
            "email": "info@atlasbilisim.com",
            "phone": "05551234567"
        }
        res = self.client.post("/api/customers", json=payload)
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertIn("id", data)
        self.assertEqual(data["name"], "Atlas Bilişim Ltd.")
        self.assertEqual(data["email"], "info@atlasbilisim.com")
        self.assertEqual(data["phone"], "05551234567")

    def test_create_customer_validation_errors(self):
        """Hatalı veri gönderildiğinde 400 Bad Request dönmeli."""
        self.login(self.biz1_id)

        # 1. Boş isim
        res1 = self.client.post("/api/customers", json={"name": "   "})
        self.assertEqual(res1.status_code, 400)

        # 2. Geçersiz e-posta
        res2 = self.client.post("/api/customers", json={"name": "Test Müşteri", "email": "gecersiz-eposta"})
        self.assertEqual(res2.status_code, 400)

        # 3. Fazla uzun telefon
        res3 = self.client.post("/api/customers", json={"name": "Test", "phone": "1" * 35})
        self.assertEqual(res3.status_code, 400)

    def test_list_and_search_customers(self):
        """Müşteriler alfabetik listelenmeli ve ?q= parametresiyle filtrelenebilmeli."""
        self.login(self.biz1_id)
        self.client.post("/api/customers", json={"name": "Zeynep Danışmanlık", "email": "zeynep@danismanlik.com"})
        self.client.post("/api/customers", json={"name": "Ahmet Lojistik", "phone": "05321112233"})

        # Tümünü listele (Alfabetik sıra: Ahmet önce gelmeli)
        res_list = self.client.get("/api/customers")
        self.assertEqual(res_list.status_code, 200)
        items = res_list.get_json()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["name"], "Ahmet Lojistik")
        self.assertEqual(items[1]["name"], "Zeynep Danışmanlık")

        # Arama testi: 'Zeynep'
        res_search = self.client.get("/api/customers?q=Zeynep")
        self.assertEqual(res_search.status_code, 200)
        search_items = res_search.get_json()
        self.assertEqual(len(search_items), 1)
        self.assertEqual(search_items[0]["name"], "Zeynep Danışmanlık")

    def test_update_customer(self):
        """Müşteri bilgileri güncellenebilmeli (PUT /api/customers/<id>)."""
        self.login(self.biz1_id)
        create_res = self.client.post("/api/customers", json={"name": "Eski İsim", "email": "eski@mail.com"})
        cust_id = create_res.get_json()["id"]

        update_res = self.client.put(f"/api/customers/{cust_id}", json={
            "name": "Yeni İsim Ticaret",
            "email": "yeni@mail.com",
            "phone": "05001112233"
        })
        self.assertEqual(update_res.status_code, 200)
        data = update_res.get_json()
        self.assertEqual(data["name"], "Yeni İsim Ticaret")
        self.assertEqual(data["email"], "yeni@mail.com")

    def test_delete_customer(self):
        """Müşteri silinebilmeli (DELETE 204) ve silindikten sonra 404 dönmeli."""
        self.login(self.biz1_id)
        create_res = self.client.post("/api/customers", json={"name": "Silinecek Müşteri"})
        cust_id = create_res.get_json()["id"]

        del_res = self.client.delete(f"/api/customers/{cust_id}")
        self.assertEqual(del_res.status_code, 204)

        get_res = self.client.get(f"/api/customers/{cust_id}")
        self.assertEqual(get_res.status_code, 404)

    def test_business_data_isolation(self):
        """1. İşletmenin eklediği müşteriyi 2. İşletme göremez ve silemez."""
        # 1. İşletme müşteri ekler
        self.login(self.biz1_id)
        create_res = self.client.post("/api/customers", json={"name": "İşletme 1 Özel Müşteri"})
        cust_id = create_res.get_json()["id"]

        # 2. İşletme giriş yapar
        self.login(self.biz2_id)
        # 2. İşletme listesinde görmemeli
        res_list = self.client.get("/api/customers")
        self.assertEqual(len(res_list.get_json()), 0)

        # 2. İşletme detayını çekmeye çalışırsa 404 almalı
        res_get = self.client.get(f"/api/customers/{cust_id}")
        self.assertEqual(res_get.status_code, 404)

        # 2. İşletme silmeye çalışırsa 404 almalı
        res_del = self.client.delete(f"/api/customers/{cust_id}")
        self.assertEqual(res_del.status_code, 404)


if __name__ == "__main__":
    unittest.main()
