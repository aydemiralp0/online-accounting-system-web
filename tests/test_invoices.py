"""Automated integration tests for Invoice and Payment CRUD APIs."""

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


class InvoiceApiTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        schema_path = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            # 1. İşletme ve kullanıcı
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Test Atölyesi",))
            self.biz_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("testuser", hash_password("pass1234"), self.biz_id),
            )
            # Başlangıç kategorileri
            server.starter_categories(conn, self.biz_id)

            # Örnek müşteri
            cur_cust = conn.execute(
                "INSERT INTO customers (business_id, name, email) VALUES (?, ?, ?)",
                (self.biz_id, "Teknoloji A.Ş.", "muhasebe@teknoloji.com")
            )
            self.customer_id = cur_cust.lastrowid
            conn.commit()
        finally:
            conn.close()

        server.app.config["TESTING"] = True
        self.client = server.app.test_client()

    def tearDown(self):
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except OSError:
            pass

    def login(self):
        with self.client.session_transaction() as sess:
            sess["business_id"] = self.biz_id
            sess["username"] = "testuser"

    def test_unauthorized_access(self):
        """Oturumsuz fatura istekleri 401 Unauthorized dönmeli."""
        self.assertEqual(self.client.get("/api/invoices").status_code, 401)
        self.assertEqual(self.client.post("/api/invoices", json={}).status_code, 401)

    def test_create_invoice_success(self):
        """Fatura ve kalemlerinin eksiksiz oluşturulması (201 Created)."""
        self.login()
        payload = {
            "customer_id": self.customer_id,
            "invoice_number": "FTR-2026-001",
            "issue_date": "2026-11-01",
            "due_date": "2026-11-20",
            "items": [
                {"description": "Web Tasarım ve Geliştirme", "quantity": 1, "unit_amount_cents": 1500000},
                {"description": "Yıllık Sunucu Barındırma", "quantity": 2, "unit_amount_cents": 250000}
            ]
        }
        res = self.client.post("/api/invoices", json=payload)
        self.assertEqual(res.status_code, 201)
        data = res.get_json()

        self.assertIn("id", data)
        self.assertEqual(data["invoice_number"], "FTR-2026-001")
        self.assertEqual(data["status"], "unpaid")
        self.assertEqual(data["total_cents"], 2000000)  # 15.000 + 2 * 2.500 = 20.000 TL (2.000.000 kuruş)
        self.assertEqual(data["paid_cents"], 0)
        self.assertEqual(data["remaining_cents"], 2000000)
        self.assertEqual(len(data["items"]), 2)

    def test_create_invoice_validation(self):
        """Hatalı fatura verileri için 400 / 404 / 409 dönmeli."""
        self.login()

        # 1. Kalemsiz fatura
        res1 = self.client.post("/api/invoices", json={
            "customer_id": self.customer_id,
            "invoice_number": "FTR-X",
            "issue_date": "2026-11-01",
            "due_date": "2026-11-10",
            "items": []
        })
        self.assertEqual(res1.status_code, 400)

        # 2. Vade tarihi düzenleme tarihinden önce
        res2 = self.client.post("/api/invoices", json={
            "customer_id": self.customer_id,
            "invoice_number": "FTR-X",
            "issue_date": "2026-11-10",
            "due_date": "2026-11-01",
            "items": [{"description": "Hizmet", "quantity": 1, "unit_amount_cents": 10000}]
        })
        self.assertEqual(res2.status_code, 400)

        # 3. Var olmayan müşteri
        res3 = self.client.post("/api/invoices", json={
            "customer_id": 99999,
            "invoice_number": "FTR-X",
            "issue_date": "2026-11-01",
            "due_date": "2026-11-10",
            "items": [{"description": "Hizmet", "quantity": 1, "unit_amount_cents": 10000}]
        })
        self.assertEqual(res3.status_code, 404)

    def test_invoice_payment_and_income_integration(self):
        """Tahsilat girildiğinde otomatik transactions gelir kaydı oluşmalı ve durum güncellenmeli."""
        self.login()
        create_res = self.client.post("/api/invoices", json={
            "customer_id": self.customer_id,
            "invoice_number": "FTR-PAY-01",
            "issue_date": "2026-11-01",
            "due_date": "2026-11-15",
            "items": [{"description": "Danışmanlık Hizmeti", "quantity": 1, "unit_amount_cents": 1000000}]
        })
        inv_id = create_res.get_json()["id"]

        # 1. Kısmi ödeme yap: 4.000 TL (400.000 kuruş)
        pay_res = self.client.post(f"/api/invoices/{inv_id}/payments", json={
            "amount_cents": 400000,
            "payment_date": "2026-11-05"
        })
        self.assertEqual(pay_res.status_code, 201)
        pay_data = pay_res.get_json()
        self.assertEqual(pay_data["invoice_status"], "partially_paid")
        self.assertIn("transaction_id", pay_data)

        # 2. Gelir hareketlerinde otomatik işlem oluştu mu?
        tx_res = self.client.get("/api/transactions")
        self.assertEqual(tx_res.status_code, 200)
        tx_items = tx_res.get_json()
        self.assertTrue(any(t["id"] == pay_data["transaction_id"] and t["cents"] == 400000 and t["type"] == "income" for t in tx_items))

        # 3. Kalan tutardan fazla ödeme denenirse engellenmeli (kalan 6.000 iken 7.000 ödeme denemesi)
        overpay_res = self.client.post(f"/api/invoices/{inv_id}/payments", json={
            "amount_cents": 700000,
            "payment_date": "2026-11-06"
        })
        self.assertEqual(overpay_res.status_code, 400)

        # 4. Kalan 6.000 TL ödendiğinde durum 'paid' olmalı
        full_pay_res = self.client.post(f"/api/invoices/{inv_id}/payments", json={
            "amount_cents": 600000,
            "payment_date": "2026-11-06"
        })
        self.assertEqual(full_pay_res.status_code, 201)
        self.assertEqual(full_pay_res.get_json()["invoice_status"], "paid")

        # 5. Fatura detayında toplam, ödenen ve kalan kontrolü
        detail_res = self.client.get(f"/api/invoices/{inv_id}")
        inv_data = detail_res.get_json()
        self.assertEqual(inv_data["status"], "paid")
        self.assertEqual(inv_data["paid_cents"], 1000000)
        self.assertEqual(inv_data["remaining_cents"], 0)
        self.assertEqual(len(inv_data["payments"]), 2)


if __name__ == "__main__":
    unittest.main()
