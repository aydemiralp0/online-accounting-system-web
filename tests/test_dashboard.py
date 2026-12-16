"""Automated integration tests for Dashboard Analytics API (Chart.js backend)."""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import server
from database.init_db import hash_password


class DashboardApiTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        schema_path = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Analitik Test Ltd.",))
            self.biz_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("analytics_user", hash_password("pass1234"), self.biz_id),
            )
            server.starter_categories(conn, self.biz_id)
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
            sess["username"] = "analytics_user"

    def test_unauthorized_dashboard_access(self):
        """Oturum açmamış kullanıcılar özet paneline erişemez (401 dönmeli)."""
        res = self.client.get("/api/dashboard/summary")
        self.assertEqual(res.status_code, 401)

    def test_invalid_query_parameters(self):
        """Geçersiz yıl veya ay parametrelerinde 400 Bad Request dönmeli."""
        self.login()
        self.assertEqual(self.client.get("/api/dashboard/summary?year=1890").status_code, 400)
        self.assertEqual(self.client.get("/api/dashboard/summary?month=15").status_code, 400)

    def test_dashboard_summary_calculations(self):
        """Kartlar, 12 aylık zaman serisi, kategori dağılımı ve bekleyen faturalar doğru hesaplanmalı."""
        self.login()

        # 1. Gelir ve gider işlemleri ekle
        # Ekim ayı geliri: 8.000 TL
        self.client.post("/api/transactions", json={
            "type": "income", "cents": 800000, "date": "2026-10-15",
            "category": "Hizmet geliri", "description": "Ekim Danışmanlık"
        })
        # Kasım ayı gelirleri: 10.000 TL + 5.000 TL = 15.000 TL
        self.client.post("/api/transactions", json={
            "type": "income", "cents": 1000000, "date": "2026-11-05",
            "category": "Hizmet geliri", "description": "Web Projesi"
        })
        self.client.post("/api/transactions", json={
            "type": "income", "cents": 500000, "date": "2026-11-10",
            "category": "Ürün satışı", "description": "Yazılım Lisansı"
        })
        # Kasım ayı giderleri: 4.000 TL (Kira) + 1.000 TL (Faturalar) = 5.000 TL
        self.client.post("/api/transactions", json={
            "type": "expense", "cents": 400000, "date": "2026-11-08",
            "category": "Kira", "description": "Ofis Kirası"
        })
        self.client.post("/api/transactions", json={
            "type": "expense", "cents": 100000, "date": "2026-11-12",
            "category": "Faturalar", "description": "Elektrik ve İnternet"
        })

        # 2. Müşteri ve Faturalar ekle (Bekleyen alacaklar için)
        cust_res = self.client.post("/api/customers", json={"name": "Hedef Holding"})
        cust_id = cust_res.get_json()["id"]

        # Vadesi geçmiş fatura: 15.000 TL (Ödenmedi)
        self.client.post("/api/invoices", json={
            "customer_id": cust_id, "invoice_number": "FTR-GECIKMIS-01",
            "issue_date": "2026-09-01", "due_date": "2026-09-30",
            "items": [{"description": "Eski Danışmanlık", "quantity": 1, "unit_amount_cents": 1500000}]
        })

        # Gelecek vadeli fatura: 10.000 TL, 3.000 TL'si ödendi
        # Vade tarihi her zaman bugünden bir gün sonrası olsun.
        future_due_date = (date.today() + timedelta(days=1)).isoformat()

        inv_future_res = self.client.post("/api/invoices", json={
            "customer_id": cust_id,
            "invoice_number": "FTR-GELECEK-02",
            "issue_date": "2026-11-01",
            "due_date": future_due_date,
            "items": [{"description": "Gelecek Hizmet", "quantity": 1, "unit_amount_cents": 1000000}]
        })

        inv_future_id = inv_future_res.get_json()["id"]
        self.client.post(f"/api/invoices/{inv_future_id}/payments", json={
            "amount_cents": 300000, "payment_date": "2026-11-02"
        })

        # 3. Analitik API'sini çağır (Kasım 2026)
        res = self.client.get("/api/dashboard/summary?year=2026&month=11")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()

        # Kart Kontrolleri
        cards = data["cards"]
        # Kasım gelir: 15.000 + faturadan otomatik gelen 3.000 = 18.000 TL (1.800.000 kuruş)
        self.assertEqual(cards["income_cents"], 1800000)
        # Kasım gider: 5.000 TL (500.000 kuruş)
        self.assertEqual(cards["expense_cents"], 500000)
        # Kasım dönem farkı (kâr): 18.000 - 5.000 = 13.000 TL
        self.assertEqual(cards["net_cents"], 1300000)
        # Toplam bekleyen alacak: 15.000 (eski) + 7.000 (kalan) = 22.000 TL (2.200.000 kuruş)
        self.assertEqual(cards["pending_receivables_cents"], 2200000)
        # Vadesi geçmiş alacak: 15.000 TL (1.500.000 kuruş)
        self.assertEqual(cards["overdue_receivables_cents"], 1500000)

        # 12 Aylık Zaman Serisi Kontrolleri (Chart.js için)
        series = data["charts"]["monthly_series"]
        self.assertEqual(len(series), 12)
        # 10. Ay (Ekim) kontrolü
        month_10 = series[9]
        self.assertEqual(month_10["income_cents"], 800000)
        self.assertEqual(month_10["net_cents"], 800000)
        # 11. Ay (Kasım) kontrolü
        month_11 = series[10]
        self.assertEqual(month_11["income_cents"], 1800000)
        self.assertEqual(month_11["expense_cents"], 500000)
        self.assertEqual(month_11["net_cents"], 1300000)

        # Kategori Dağılımı Kontrolleri (Donut grafik için)
        cat_breakdown = data["charts"]["categories_breakdown"]
        self.assertEqual(len(cat_breakdown), 2)
        self.assertEqual(cat_breakdown[0]["category"], "Kira")
        self.assertEqual(cat_breakdown[0]["percentage"], 80.0)
        self.assertEqual(cat_breakdown[1]["category"], "Faturalar")
        self.assertEqual(cat_breakdown[1]["percentage"], 20.0)

        # Listeler
        self.assertGreater(len(data["lists"]["recent_transactions"]), 0)
        pending_list = data["lists"]["pending_invoices"]
        self.assertEqual(len(pending_list), 2)
        # En vadesi geçmiş olan önce gelmeli
        self.assertEqual(pending_list[0]["invoice_number"], "FTR-GECIKMIS-01")
        self.assertTrue(pending_list[0]["is_overdue"])


if __name__ == "__main__":
    unittest.main()
