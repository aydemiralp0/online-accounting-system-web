"""Automated integration tests for Excel (CSV) and PDF Report Export APIs."""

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


class ReportsExportApiTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)

        schema_path = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
        conn = sqlite3.connect(self.temp_db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(schema_path.read_text(encoding="utf-8"))
            cur = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Kuzey Bilişim A.Ş.",))
            self.biz_id = cur.lastrowid
            conn.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                ("report_user", hash_password("pass1234"), self.biz_id),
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
            sess["username"] = "report_user"

    def test_unauthorized_exports(self):
        """Oturumsuz rapor indirme istekleri 401 dönmeli."""
        self.assertEqual(self.client.get("/api/reports/transactions/export").status_code, 401)
        self.assertEqual(self.client.get("/api/reports/invoices/export").status_code, 401)
        self.assertEqual(self.client.get("/api/reports/invoices/1/pdf").status_code, 401)
        self.assertEqual(self.client.get("/api/reports/summary/pdf").status_code, 401)

    def test_export_transactions_csv(self):
        """İşlemler Excel uyumlu UTF-8 BOM ve noktalı virgüllü CSV olarak indirilebilmeli."""
        self.login()
        self.client.post("/api/transactions", json={
            "type": "income", "cents": 2500000, "date": "2026-11-01",
            "category": "Hizmet geliri", "description": "Kurumsal Yazılım Satışı"
        })

        res = self.client.get("/api/reports/transactions/export")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/csv", res.headers.get("Content-Type", ""))
        self.assertIn("attachment; filename=", res.headers.get("Content-Disposition", ""))

        text = res.data.decode("utf-8")
        # UTF-8 BOM kontrolü (\ufeff)
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("Tarih;İşlem Türü;Kategori;Açıklama;Tutar (TL)", text)
        self.assertIn("Kurumsal Yazılım Satışı", text)
        self.assertIn("25000,00", text)

    def test_export_invoices_csv(self):
        """Fatura listesi Excel CSV olarak doğru başlıklarla indirilebilmeli."""
        self.login()
        cust_res = self.client.post("/api/customers", json={"name": "Yıldız Holding"})
        cust_id = cust_res.get_json()["id"]

        self.client.post("/api/invoices", json={
            "customer_id": cust_id, "invoice_number": "FTR-EXCEL-01",
            "issue_date": "2026-11-01", "due_date": "2026-11-25",
            "items": [{"description": "Sunucu Kurulumu", "quantity": 1, "unit_amount_cents": 1200000}]
        })

        res = self.client.get("/api/reports/invoices/export")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/csv", res.headers.get("Content-Type", ""))

        text = res.data.decode("utf-8")
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("Fatura No;Müşteri;Düzenleme Tarihi;Vade Tarihi;Durum;Toplam Tutar (TL);Tahsil Edilen (TL);Kalan Bakiye (TL)", text)
        self.assertIn("FTR-EXCEL-01", text)
        self.assertIn("Yıldız Holding", text)

    def test_export_invoice_pdf(self):
        """Fatura için gerçek binary PDF çıktısı (%PDF-) üretilmeli."""
        self.login()
        cust_res = self.client.post("/api/customers", json={"name": "Demir Çelik Sanayi"})
        cust_id = cust_res.get_json()["id"]

        inv_res = self.client.post("/api/invoices", json={
            "customer_id": cust_id, "invoice_number": "FTR-PDF-99",
            "issue_date": "2026-11-01", "due_date": "2026-11-15",
            "items": [
                {"description": "ERP Entegrasyonu", "quantity": 1, "unit_amount_cents": 3500000},
                {"description": "Kullanıcı Eğitimi", "quantity": 3, "unit_amount_cents": 500000}
            ]
        })
        inv_id = inv_res.get_json()["id"]

        # Kısmi tahsilat yap
        self.client.post(f"/api/invoices/{inv_id}/payments", json={
            "amount_cents": 2000000, "payment_date": "2026-11-05"
        })

        res = self.client.get(f"/api/reports/invoices/{inv_id}/pdf")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("Content-Type"), "application/pdf")
        self.assertIn("fatura_FTR-PDF-99.pdf", res.headers.get("Content-Disposition", ""))

        # Standart PDF dosya başlığı kontrolü
        self.assertTrue(res.data.startswith(b"%PDF-"))

    def test_export_summary_pdf(self):
        """Aylık mali özet için gerçek binary PDF çıktısı üretilmeli."""
        self.login()
        self.client.post("/api/transactions", json={
            "type": "income", "cents": 4000000, "date": "2026-11-02",
            "category": "Hizmet geliri", "description": "Aylık Bakım Bedeli"
        })

        res = self.client.get("/api/reports/summary/pdf?year=2026&month=11")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("Content-Type"), "application/pdf")
        self.assertIn("mali_ozet_2026_11.pdf", res.headers.get("Content-Disposition", ""))
        self.assertTrue(res.data.startswith(b"%PDF-"))

    def test_export_summary_pdf_with_invoices_and_all_sections(self):
        """Faturalı/gecikmiş verilerle özet PDF'i hatasız üretilmeli (regresyon)."""
        self.login()
        cust = self.client.post("/api/customers", json={"name": "Ege Tasarım Stüdyosu"}).get_json()
        self.client.post("/api/invoices", json={
            "customer_id": cust["id"], "invoice_number": "FTR-OZET-1",
            "issue_date": "2026-01-05", "due_date": "2026-01-20",
            "items": [{"description": "Tasarım", "quantity": 2, "unit_amount_cents": 150000}],
        })
        self.client.post("/api/transactions", json={
            "type": "expense", "cents": 250000, "date": "2026-11-05",
            "category": "Kira", "description": "Ofis kirası"
        })
        for month in (1, 11):
            res = self.client.get(f"/api/reports/summary/pdf?year=2026&month={month}")
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.data.startswith(b"%PDF-"))

    def test_export_summary_pdf_empty_period_and_bad_params(self):
        self.login()
        self.assertEqual(self.client.get("/api/reports/summary/pdf?year=2024&month=2").status_code, 200)
        self.assertEqual(self.client.get("/api/reports/summary/pdf?year=1800&month=2").status_code, 400)
        self.assertEqual(self.client.get("/api/reports/summary/pdf?year=2026&month=13").status_code, 400)

    def test_fmt_tl_turkish_format(self):
        self.assertEqual(server.fmt_tl(123456789), "1.234.567,89 TL")
        self.assertEqual(server.fmt_tl(-5000), "-50,00 TL")
        self.assertEqual(server.fmt_tl(0), "0,00 TL")


if __name__ == "__main__":
    unittest.main()
