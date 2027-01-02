"""Automated integration tests for Excel (CSV) and PDF Report Export APIs."""

import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import server
from tests.helpers import renumber, sign_in
from database.init_db import hash_password
from hesap.pdf import fmt_money


class RecordingCanvas(server.canvas.Canvas):
    """Real PDF canvas that also remembers what was written where."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.texts = []  # (sayfa, sol, y, sağ, metin)
        self.boxes = []  # (sayfa, sol, alt, sağ, üst, metin)
        self.rules = []  # (sayfa, y): yatay çizgiler
        RecordingCanvas.last = self

    def _record(self, left, y, text):
        width = self.stringWidth(text, self._fontname, self._fontsize)
        self.texts.append((self.getPageNumber(), left, y, left + width, text))
        # DejaVu harfleri satır çizgisinin 0,24 altından İ, Ğ gibi harflerde 0,93 üstüne uzanır.
        self.boxes.append((self.getPageNumber(), left, y - 0.24 * self._fontsize, left + width,
                           y + 0.93 * self._fontsize, text))
        return width

    def drawString(self, x, y, text, *args, **kwargs):
        self._record(x, y, text)
        super().drawString(x, y, text, *args, **kwargs)

    def drawRightString(self, x, y, text, *args, **kwargs):
        self._record(x - self.stringWidth(text, self._fontname, self._fontsize), y, text)
        super().drawRightString(x, y, text, *args, **kwargs)

    def line(self, x1, y1, x2, y2):
        self.rules.append((self.getPageNumber(), y1))
        super().line(x1, y1, x2, y2)

    def on_page(self, page):
        return [t[4] for t in self.texts if t[0] == page]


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
        sign_in(self.client, self.biz_id)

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
            "customer_id": cust_id,
            "issue_date": "2026-11-01", "due_date": "2026-11-25",
            "items": [{"description": "Sunucu Kurulumu", "quantity_milli": 1000, "unit_amount_cents": 1200000, "vat_rate": 0}]
        })

        res = self.client.get("/api/reports/invoices/export")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/csv", res.headers.get("Content-Type", ""))

        text = res.data.decode("utf-8")
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("Fatura No;Müşteri;Düzenleme Tarihi;Vade Tarihi;Durum;Toplam Tutar (TL);Tahsil Edilen (TL);İade Edilen (TL);Kalan Bakiye (TL)", text)
        self.assertIn("FTR-2026-001", text)
        self.assertIn("Yıldız Holding", text)

    def test_export_invoice_pdf(self):
        """Fatura için gerçek binary PDF çıktısı (%PDF-) üretilmeli."""
        self.login()
        cust_res = self.client.post("/api/customers", json={"name": "Demir Çelik Sanayi"})
        cust_id = cust_res.get_json()["id"]

        inv_res = self.client.post("/api/invoices", json={
            "customer_id": cust_id,
            "issue_date": "2026-11-01", "due_date": "2026-11-15",
            "items": [
                {"description": "ERP Entegrasyonu", "quantity_milli": 1000, "unit_amount_cents": 3500000, "vat_rate": 0},
                {"description": "Kullanıcı Eğitimi", "quantity_milli": 3000, "unit_amount_cents": 500000, "vat_rate": 0}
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
        self.assertIn("fatura_FTR-2026-001.pdf", res.headers.get("Content-Disposition", ""))

        # Standart PDF dosya başlığı kontrolü
        self.assertTrue(res.data.startswith(b"%PDF-"))

    def create_invoice(self, number, items=None, customer_name="Şişli Ofis Ltd."):
        customer = self.client.post("/api/customers", json={"name": customer_name}).get_json()
        response = self.client.post("/api/invoices", json={
            "customer_id": customer["id"],
            "issue_date": "2026-11-01", "due_date": "2026-11-15",
            "items": items or [{"description": "Hizmet", "quantity_milli": 1000, "unit_amount_cents": 10000, "vat_rate": 0}],
        })
        if response.status_code == 201:
            renumber(response.get_json()["id"], number)
        return response

    def test_invoice_pdf_filename_is_a_safe_header(self):
        self.login()
        cases = {
            "ŞB-1": ("fatura_SB-1.pdf", "fatura_ŞB-1.pdf"),
            "ığİĞ 9": ("fatura_igIG_9.pdf", "fatura_ığİĞ 9.pdf"),
            'A"B/C\\D': ("fatura_A_B_C_D.pdf", "fatura_A_B_C_D.pdf"),
            "2026/11;x=1": ("fatura_2026_11_x_1.pdf", "fatura_2026_11;x=1.pdf"),
            "请求": ("fatura___.pdf", "fatura_请求.pdf"),
        }
        for number, (ascii_name, full_name) in cases.items():
            with self.subTest(number):
                invoice = self.create_invoice(number).get_json()
                res = self.client.get(f"/api/reports/invoices/{invoice['id']}/pdf")
                self.assertEqual(res.status_code, 200)
                header = res.headers["Content-Disposition"]
                header.encode("ascii")
                plain, encoded = header.split("; filename*=UTF-8''")
                self.assertEqual(plain, f'attachment; filename="{ascii_name}"')
                self.assertEqual(unquote(encoded), full_name)
                self.assertNotIn(";", encoded)

    def test_old_invoice_number_with_newline_can_still_be_downloaded(self):
        self.login()
        invoice = self.create_invoice("ESKI\r\n1").get_json()
        res = self.client.get(f"/api/reports/invoices/{invoice['id']}/pdf")
        self.assertEqual(res.status_code, 200)
        self.assertIn('filename="fatura_ESKI__1.pdf"', res.headers["Content-Disposition"])

    def render_pdf(self, url):
        """Return the raw PDF and the canvas that recorded its texts."""
        with mock.patch.object(server.canvas, "Canvas", RecordingCanvas):
            res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data.startswith(b"%PDF-"))
        return res.data, RecordingCanvas.last

    def assert_no_overlap(self, drawn):
        """Texts on the same line must not touch and must stay inside the page."""
        lines = {}
        for page, left, y, right, text in drawn.texts:
            if text:
                lines.setdefault((page, round(y, 1)), []).append((left, right, text))
        for entries in lines.values():
            entries.sort()
            self.assertGreaterEqual(entries[0][0], 30, entries[0])
            self.assertLessEqual(entries[-1][1], 566, entries[-1])
            for before, after in zip(entries, entries[1:]):
                self.assertLess(before[1], after[0], (before[2], after[2]))

    def test_invoice_pdf_keeps_turkish_letters(self):
        self.login()
        invoice = self.create_invoice(
            "ŞĞİ-9", [{"description": "Şişli ofis ığdır çözümü", "quantity_milli": 1000, "unit_amount_cents": 10000, "vat_rate": 20}],
            customer_name="Ağrı Çiğ Köfte İşletmesi").get_json()
        data, drawn = self.render_pdf(f"/api/reports/invoices/{invoice['id']}/pdf")
        texts = drawn.on_page(1)
        for expected in ("Kuzey Bilişim A.Ş.", "Ağrı Çiğ Köfte İşletmesi", "No: ŞĞİ-9", "Şişli ofis ığdır çözümü",
                         "MÜŞTERİ:", "Düzenleme Tarihi:", "ÖDENMEDİ", "AÇIKLAMA", "MİKTAR", "BİRİM FİYAT", "KDV", "%20",
                         "TAHSİL EDİLEN:", "KALAN BAKİYE:"):
            self.assertIn(expected, texts)
        self.assertIn(b"DejaVuSans", data)
        self.assertNotIn(b"Helvetica", data)
        self.assert_no_overlap(drawn)

    def test_summary_pdf_keeps_turkish_letters(self):
        self.login()
        self.create_invoice("ŞĞİ-9", customer_name="W" * 100)
        self.client.post("/api/transactions", json={
            "type": "expense", "cents": 99_999_999_999, "date": "2026-11-05",
            "category": "Ulaşım", "description": "Şişli–Iğdır yolculuğu " + "W" * 100})
        data, drawn = self.render_pdf("/api/reports/summary/pdf?year=2026&month=11")
        texts = [t[4] for t in drawn.texts]
        for expected in ("Mali Durum Özet Raporu", "Kasım 2026", "DÖNEM MALİ GÖSTERGELERİ", "Toplam Ödenen Gider",
                         "AYLIK GELİR / GİDER (2026)", "Ağustos", "Ulaşım", "ŞĞİ-9",
                         "GİDERLERİN KATEGORİ DAĞILIMI (Kasım 2026)", "SON İŞLEMLER (Kasım 2026)",
                         "TAHSİLAT BEKLEYEN FATURALAR", "MÜŞTERİ"):
            self.assertIn(expected, texts)
        self.assertTrue(any(t.startswith("Şişli–Iğdır yolculuğu W") and t.endswith("…") for t in texts))
        self.assertNotIn(b"Helvetica", data)
        self.assert_no_overlap(drawn)

    def test_long_invoice_pdf_continues_on_new_pages(self):
        self.login()
        items = [{"description": f"Kalem {i}", "quantity_milli": 1000, "unit_amount_cents": 10000 + i, "vat_rate": 20}
                 for i in range(1, 61)]
        invoice = self.create_invoice("FTR-60", items).get_json()
        _, drawn = self.render_pdf(f"/api/reports/invoices/{invoice['id']}/pdf")
        texts = [t[4] for t in drawn.texts]
        self.assertEqual([t for t in texts if t.startswith("Kalem ")], [f"Kalem {i}" for i in range(1, 61)])
        self.assertTrue(all(t[2] >= 40 for t in drawn.texts), "Sayfanın altına taşan metin var")
        pages = max(t[0] for t in drawn.texts)
        self.assertGreater(pages, 1)
        for page in range(1, pages + 1):
            on_page = drawn.on_page(page)
            self.assertIn(f"Sayfa {page}", on_page)
            if any(t.startswith("Kalem ") for t in on_page):
                self.assertIn("AÇIKLAMA", on_page)
                self.assertIn("BİRİM FİYAT", on_page)
        self.assert_no_overlap(drawn)

    EMPTY = {"address": "", "tax_office": "", "tax_number": ""}
    PARTIES = {"seller": {"name": "Güneş Ticaret", **EMPTY},
               "customer": {"name": "Müşteri", "email": "", "phone": "", **EMPTY}}

    def test_invoice_totals_stay_together_for_every_length(self):
        """Kalem sayısı ne olursa olsun toplamlar tek sayfada ve altbilginin üstünde kalmalı."""
        labels = ("ARA TOPLAM:", "KDV (%20):", "GENEL TOPLAM:", "TAHSİL EDİLEN:", "KALAN BAKİYE:")
        invoice = {
            "invoice_number": "FTR-1", **self.PARTIES, "issue_date": "2026-11-01",
            "due_date": "2026-11-15", "status": "unpaid", "subtotal_cents": 9_999_999_999_999,
            "vat_breakdown": [{"vat_rate": 20, "subtotal_cents": 9_999_999_999_999, "vat_cents": 2_000_000_000_000}],
            "vat_cents": 2_000_000_000_000, "total_cents": 11_999_999_999_999, "paid_cents": 0,
            "remaining_cents": 11_999_999_999_999,
        }
        item = {"description": "Hizmet", "quantity_milli": 100_000_000, "unit": "paket",
                "unit_amount_cents": 99_999_999, "vat_rate": 20, "total_cents": 9_999_999_900_000}
        for count in range(1, 75):
            with self.subTest(count=count), mock.patch.object(server.canvas, "Canvas", RecordingCanvas):
                server.generate_invoice_pdf({**invoice, "items": [item] * count})
                drawn = RecordingCanvas.last
                spots = [(t[0], t[2]) for t in drawn.texts if t[4] in labels]
                self.assertEqual(len(spots), len(labels))
                self.assertEqual(len({page for page, _ in spots}), 1)
                self.assertGreater(min(y for _, y in spots), 50)
                self.assertEqual(sum(t[4] == "Hizmet" for t in drawn.texts), count)
                self.assert_no_overlap(drawn)

    def test_invoice_pdf_uses_turkish_amount_format(self):
        invoice = {
            "invoice_number": "FTR-1", **self.PARTIES, "issue_date": "2026-11-01",
            "due_date": "2026-11-15", "status": "partially_paid", "subtotal_cents": 246900,
            "vat_breakdown": [{"vat_rate": 20, "subtotal_cents": 246900, "vat_cents": 49380}],
            "vat_cents": 49380, "total_cents": 296280, "paid_cents": 100000, "remaining_cents": 196280,
        }
        item = {"description": "Hizmet", "quantity_milli": 2000, "unit": "adet", "unit_amount_cents": 123450, "vat_rate": 20,
                "total_cents": 246900}
        with mock.patch.object(server.canvas, "Canvas", RecordingCanvas):
            server.generate_invoice_pdf({**invoice, "items": [item]})
        amounts = [t[4] for t in RecordingCanvas.last.texts if t[4].endswith(" TL")]
        self.assertEqual(sorted(amounts), sorted([
            "1.234,50 TL", "2.469,00 TL", "2.469,00 TL", "493,80 TL", "2.962,80 TL", "1.000,00 TL", "1.962,80 TL",
        ]))

    def draw_mixed_invoice(self, items):
        """PDF of an invoice made through the API; ``items`` are (description, whole quantity, cents, VAT rate)."""
        self.login()
        keys = ("description", "quantity_milli", "unit_amount_cents", "vat_rate")
        items = [(text, quantity * 1000, cents, rate) for text, quantity, cents, rate in items]
        number = f"FTR-{len(self.client.get('/api/invoices').get_json())}"
        response = self.create_invoice(number, [dict(zip(keys, item, strict=True)) for item in items])
        self.assertEqual(response.status_code, 201, response.get_json())
        _, drawn = self.render_pdf(f"/api/reports/invoices/{response.get_json()['id']}/pdf")
        self.assert_clean_layout(drawn)
        return response.get_json(), drawn

    def test_invoice_pdf_shows_every_vat_rate(self):
        cases = {
            (20, 10, 20, 0, 1): ["ARA TOPLAM:", "KDV (%1):", "KDV (%10):", "KDV (%20):"],
            (20, 20): ["ARA TOPLAM:", "KDV (%20):"], (10, 0): ["ARA TOPLAM:", "KDV (%10):"], (0, 0): [],
        }
        for rates, labels in cases.items():
            with self.subTest(rates):
                invoice, drawn = self.draw_mixed_invoice([(f"Kalem {rate}", 2, 123450, rate) for rate in rates])
                texts = drawn.on_page(1)
                self.assertEqual([t for t in texts if re.fullmatch("%[0-9]+", t)], [f"%{rate}" for rate in rates])
                self.assertEqual([t for t in texts if t.startswith(("ARA", "KDV ("))], labels)
                for group in invoice["vat_breakdown"]:
                    if group["vat_rate"]:
                        after = texts[texts.index(f"KDV (%{group['vat_rate']}):") + 1]
                        self.assertEqual(after, server.fmt_tl(group["vat_cents"]))

    def test_vat_column_fits_the_largest_values(self):
        """En büyük miktar, birim fiyat ve tutar ile 200 karakterlik açıklama yan yana da çakışmaz."""
        for text in ("Ğ" * 200, "W" * 200, "Uzun açıklamalı hizmet " * 8):
            with self.subTest(text[:5]):
                _, drawn = self.draw_mixed_invoice([
                    (text, 100_000, 99_999_990, 20), (text, 1, 99_999, 10), (text, 1, 1, 0)])
                self.assertIn("99.999.990.000,00 TL", [t[4] for t in drawn.texts])
                _, drawn = self.draw_mixed_invoice([(text, 99, 99_999_999_999, 20), (text, 1, 99, 1)])
                self.assertIn("999.999.999,99 TL", [t[4] for t in drawn.texts])

    def test_quantity_column_shows_the_unit(self):
        self.login()
        items = [{"description": text, "quantity_milli": milli, "unit": unit, "unit_amount_cents": 99_999_999, "vat_rate": 20}
                 for text, milli, unit in (("Danışmanlık", 1500, "saat"), ("W" * 200, 99_999_999, "paket"),
                                           ("Ğ" * 200, 1, "gram"), ("Boya", 2750, "m²"), ("Kira", 12_000, "ay"))]
        for number, item in enumerate(items):
            with self.subTest(item["unit"]):
                response = self.create_invoice(f"FTR-{number}", [item])
                self.assertEqual(response.status_code, 201, response.get_json())
                _, drawn = self.render_pdf(f"/api/reports/invoices/{response.get_json()['id']}/pdf")
                self.assert_clean_layout(drawn)
                quantity = ("1,5 saat", "99999,999 paket", "0,001 gram", "2,75 m²", "12 ay")[number]
                texts = [t[4] for t in drawn.texts]
                self.assertIn(quantity, texts)
                self.assertIn(server.fmt_tl(response.get_json()["items"][0]["total_cents"]), texts)

    def test_totals_with_every_rate_stay_together(self):
        for count in range(1, 60):
            with self.subTest(count):
                invoice, drawn = self.draw_mixed_invoice(
                    [(f"Kalem {i}", 1, 100 + i, (20, 10, 1, 0)[i % 4]) for i in range(count)])
                spots = [t[0] for t in drawn.texts if t[4].endswith(":") and t[4].startswith(
                    ("ARA", "KDV (", "GENEL", "TAHSİL", "KALAN"))]
                self.assertEqual(len(spots), 4 + min(3, count))
                self.assertEqual(len(set(spots)), 1)
                self.assertEqual(sum(t[4].startswith("Kalem ") for t in drawn.texts), count)

    def test_long_descriptions_wrap_instead_of_being_cut(self):
        self.login()
        sentence = "İstanbul Beyoğlu şubesi için yıllık bakım, güncelleme ve çağrı desteği hizmeti (üçüncü dönem)"
        solid = "Ğ" * 200
        items = [{"description": text, "quantity_milli": 100_000_000, "unit_amount_cents": 10_000_000, "vat_rate": 20}
                 for text in (sentence, solid)]
        customer = "Müşteri Ünvanı Uzun Şirketler Grubu Sanayi ve Ticaret Anonim Şirketi İstanbul Avrupa Şubesi"
        invoice = self.create_invoice("Ş" * 50, items, customer_name=customer).get_json()
        _, drawn = self.render_pdf(f"/api/reports/invoices/{invoice['id']}/pdf")
        column = [t[4] for t in drawn.texts if t[1] == 60]
        self.assertIn(sentence, " ".join(column))
        self.assertIn(solid, "".join(column))
        self.assertIn(customer, " ".join(t[4] for t in drawn.texts if t[1] == 50))
        self.assert_no_overlap(drawn)

    def assert_clean_layout(self, drawn, has_items=True):
        """No text touches another text, a horizontal rule or the page margins, also between lines."""
        for index, (page, left, bottom, right, top, text) in enumerate(drawn.boxes):
            self.assertGreaterEqual(left, 49.9, text)
            self.assertLessEqual(right, 545.4, text)
            self.assertGreaterEqual(bottom, 37, text)
            self.assertLessEqual(top, 842 - 30, text)
            if not text.startswith(("Hesap Ön Muhasebe Sistemi", "Sayfa ")):
                self.assertGreater(bottom, 49, f"altbilgiye taşıyor: {text}")
            for other in drawn.boxes[index + 1:]:
                apart = (other[0] != page or other[1] >= right or other[3] <= left
                         or other[2] >= top or other[4] <= bottom)
                self.assertTrue(apart, (text, other[5]))
            for rule_page, y in drawn.rules:
                self.assertFalse(rule_page == page and bottom < y < top, (text, y))
        for page in range(1, max(box[0] for box in drawn.boxes) + 1):
            on_page = drawn.on_page(page)
            if "AÇIKLAMA" in on_page and has_items:  # tablo başlığı sayfanın sonunda tek başına kalmamalı
                self.assertTrue([t for t in drawn.texts if t[0] == page and t[1] == 60 and t[4] != "AÇIKLAMA"])

    def draw_invoice(self, seller=(), customer=(), number="FTR-1", items=1):
        invoice = {
            "invoice_number": number, "seller": {**self.PARTIES["seller"], **dict(seller)},
            "customer": {**self.PARTIES["customer"], **dict(customer)},
            "issue_date": "2026-11-01", "due_date": "2026-11-15", "status": "partially_paid",
            "vat_breakdown": [{"vat_rate": 20, "subtotal_cents": 100, "vat_cents": 20}],
            "subtotal_cents": 100, "vat_cents": 20, "total_cents": 120, "paid_cents": 50, "remaining_cents": 70,
            "items": [{"description": "Hizmet", "quantity_milli": 1000, "unit": "adet", "unit_amount_cents": 100, "vat_rate": 20,
                       "total_cents": 100}] * items,
        }
        with mock.patch.object(server.canvas, "Canvas", RecordingCanvas):
            server.generate_invoice_pdf(invoice)
        self.assert_clean_layout(RecordingCanvas.last, has_items=items > 0)
        return RecordingCanvas.last

    def test_invoice_pdf_shows_the_stored_parties(self):
        self.login()
        seller = {"name": "Örnek Atölye Ltd.", "address": "Deneme Sokak No: 1\nKadıköy / İstanbul",
                  "tax_office": "Kadıköy", "tax_number": "1234567890"}
        customer = {"name": "Şişli Örnek A.Ş.", "email": "bilgi@example.com", "phone": "0212 000 00 00",
                    "address": "Hayali Cadde No: 2\nÇankaya / Ankara", "tax_office": "Çankaya", "tax_number": "11111111111"}
        self.assertEqual(self.client.put("/api/business", json=seller).status_code, 200)
        invoice = self.create_invoice("FTR-56").get_json()
        body = {key: invoice[key] for key in ("customer_id", "issue_date", "due_date", "items")}
        self.client.put(f"/api/customers/{invoice['customer_id']}", json=customer)
        self.client.put(f"/api/invoices/{invoice['id']}", json=body)
        expected = [
            "Örnek Atölye Ltd.", "Deneme Sokak No: 1", "Kadıköy / İstanbul", "Vergi Dairesi: Kadıköy", "VKN: 1234567890",
            "MÜŞTERİ:", "Şişli Örnek A.Ş.", "Hayali Cadde No: 2", "Çankaya / Ankara", "Vergi Dairesi: Çankaya",
            "T.C. Kimlik No: 11111111111", "bilgi@example.com", "Tel: 0212 000 00 00"]
        for _ in range(2):
            _, drawn = self.render_pdf(f"/api/reports/invoices/{invoice['id']}/pdf")
            self.assertEqual([t[4] for t in drawn.texts if t[1] == 50][:len(expected)], expected)
            self.assert_clean_layout(drawn)
            self.client.put("/api/business", json={"name": "Yeni Ünvan"})
            self.client.put(f"/api/customers/{invoice['customer_id']}", json={"name": "Yeni Müşteri"})
        _, drawn = self.render_pdf("/api/reports/summary/pdf?year=2026&month=11")
        self.assertIn("Yeni Ünvan", drawn.on_page(1))
        self.assertIn("Yeni Müşteri", drawn.on_page(1))

    def test_empty_details_have_no_label_and_keep_the_old_layout(self):
        drawn = self.draw_invoice(customer={"email": "bilgi@example.com"})
        self.assertFalse([t[4] for t in drawn.texts if t[4].startswith(("Vergi", "VKN", "T.C.", "Tel"))])
        places = {t[4]: (t[1], round(842 - t[2])) for t in drawn.texts}
        for text, place in {
                "Güneş Ticaret": (50, 60), "Hesap — Ön Muhasebe ve Fatura Sistemi": (50, 75), "MÜŞTERİ:": (50, 110),
                "Müşteri": (50, 125), "bilgi@example.com": (50, 140), "AÇIKLAMA": (60, 180)}.items():
            self.assertEqual(places[text], place, text)
        self.assertIn("GENEL TOPLAM:", self.draw_invoice(items=0).on_page(1))
        for field, value, line in (("address", "Adres", "Adres"), ("tax_office", "Konak", "Vergi Dairesi: Konak"),
                                   ("tax_number", "1234567890", "VKN: 1234567890")):
            for party in ("seller", "customer"):
                with self.subTest(field=field, party=party):
                    texts = self.draw_invoice(**{party: {field: value}}).on_page(1)
                    self.assertEqual([t for t in texts if t.startswith(("Adres", "Vergi", "VKN", "T.C."))], [line])

    def test_long_details_are_complete_and_do_not_overlap(self):
        """En uzun değerlerde de hiçbir metin kesilmemeli, sağdaki alanlara veya tabloya taşmamalı."""
        words = "Güneşli Işık Çiğdem Öğütücü Şirketler İnşaat Taahhüt Ğ "
        samples = {
            "words": lambda length: (words * 8)[:length].strip(),
            "wide": lambda length: "W" * length,
            "accents": lambda length: "ŞĞİ" * (length // 3),
            "narrow": lambda length: "i" * length,
            "widest": lambda length: "\u1676" * length,
            "badly packed": lambda length: " ".join(["W" * 16] * 20)[:length].strip(),
        }
        for label, sample in samples.items():
            address = "\n".join([sample(59)] * 5)
            for lines in (address, sample(300)):
                party = {"name": sample(100), "address": lines, "tax_office": sample(60), "tax_number": "12345678901"}
                customer = {**party, "email": "a" * 88 + "@example.com", "phone": sample(30)}
                for number in ("FTR-1", sample(50)):
                    for seller_is_long, customer_is_long in ((1, 1), (1, 0), (0, 1)):
                        with self.subTest(label, lines=lines.count("\n"), number=number[:5],
                                          seller=seller_is_long, customer=customer_is_long):
                            drawn = self.draw_invoice(party if seller_is_long else (),
                                                      customer if customer_is_long else (), number, items=60)
                            text = "".join("".join(t[4] for t in drawn.texts if t[1] == 50).split())
                            for value in ((party if seller_is_long else {}), (customer if customer_is_long else {})):
                                for part in value.values():
                                    self.assertIn("".join(part.split()), text)
                            right = "".join("".join(t[4] for t in drawn.texts if t[0] == 1 and t[1] > 320).split())
                            self.assertIn("".join(number.split()), right)
                            self.assertNotIn("…", "".join(t[4] for t in drawn.texts if t[0] == 1))
                            self.assertEqual(sum(t[4] == "Hizmet" for t in drawn.texts), 60)

    def test_table_moves_to_a_new_page_when_the_details_fill_the_first(self):
        """Adres uzadıkça tablo aşağı kayar; başlığı veya toplamlar sayfa altına taşmamalı."""
        for seller_length in range(0, 301, 30):
            for customer_length in range(0, 301, 30):
                drawn = self.draw_invoice(
                    {"name": "W" * 100, "address": "W" * seller_length, "tax_office": "W" * 60},
                    {"name": "W" * 100, "address": "W" * customer_length, "tax_office": "W" * 60})
                self.assertLessEqual(max(t[0] for t in drawn.texts), 2)

    def test_pdf_fonts_are_bundled_with_their_license(self):
        for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "LICENSE-dejavu.txt"):
            self.assertTrue((ROOT_DIR / "vendor" / "fonts" / name).is_file(), name)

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
            "customer_id": cust["id"],
            "issue_date": "2026-01-05", "due_date": "2026-01-20",
            "items": [{"description": "Tasarım", "quantity_milli": 2000, "unit_amount_cents": 150000, "vat_rate": 0}],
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

    def test_summary_pdf_preserves_cents_of_large_aggregate(self):
        self.login()
        total = 9_007_199_254_740_993
        report = {
            "period": {"title": "Kasım 2026"},
            "cards": {"income_cents": 0, "expense_cents": total,
                      "net_cents": -total, "pending_receivables_cents": 0},
            "charts": {"monthly_series": [{"year": 2026, "month": "11", "month_name": "Kasım",
                                         "income_cents": 0, "expense_cents": total, "net_cents": -total}],
                       "categories_breakdown": [{"category": "Kira", "cents": total, "percentage": 100.0}]},
            "lists": {"recent_transactions": [], "pending_invoices": []},
        }
        with mock.patch("hesap.reports.load_report", return_value=report):
            _, drawn = self.render_pdf("/api/reports/summary/pdf?year=2026&month=11")
        texts = [t[4] for t in drawn.texts]
        self.assertIn("90.071.992.547.409,93 TL", texts)
        self.assertIn("-90.071.992.547.409,93 TL", texts)
        self.assertIn("90.071.992.547.409,93", texts)

    def test_fmt_money_preserves_integer_cents(self):
        for cents, currency, expected in (
            (9_007_199_254_740_993, "TRY", "90.071.992.547.409,93 TL"),
            (-9_007_199_254_740_993, "USD", "-90.071.992.547.409,93 USD"),
            (2**63 - 1, "EUR", "92.233.720.368.547.758,07 EUR"),
            (123456789, "GBP", "1.234.567,89 GBP"),
            (0, "TRY", "0,00 TL"),
            (-1, "TRY", "-0,01 TL"),
            (100, "USD", "1,00 USD"),
        ):
            with self.subTest(cents=cents, currency=currency):
                self.assertEqual(fmt_money(cents, currency), expected)

    def test_fmt_tl_turkish_format(self):
        self.assertEqual(server.fmt_tl(123456789), "1.234.567,89 TL")
        self.assertEqual(server.fmt_tl(-5000), "-50,00 TL")
        self.assertEqual(server.fmt_tl(0), "0,00 TL")


if __name__ == "__main__":
    unittest.main()
