"""CSV'den işlem ve müşteri aktarma (#64)."""

from contextlib import closing
import sqlite3
import time
import unittest

import server
from hesap.imports import parse_amount
from tests.helpers import sign_in
from tests.test_line_vat import LineVatCase, line

HEADER = "Tarih;İşlem Türü;Kategori;Açıklama;Tutar (TL)\n"
SALE = {"type": "income", "date": "2026-02-01", "category": "Hizmet geliri", "description": "Satış", "cents": 123450}


class ImportCase(LineVatCase):
    kind = "transactions"

    def preview(self, csv, status=200):
        response = self.client.post(f"/api/imports/{self.kind}/preview", json={"csv": csv})
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()["rows"] if status == 200 else response.get_json()["error"]

    def save(self, records, status=201):
        response = self.client.post(f"/api/imports/{self.kind}", json={"records": records})
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()["imported"] if status == 201 else response.get_json()["error"]

    def stored(self):
        return self.ok(self.client.get(f"/api/{self.kind}"))


class TransactionImportTests(ImportCase):
    def only(self, row):
        (result,) = self.preview(HEADER + row)
        return result

    def test_preview_reads_the_rows_without_saving(self):
        rows = self.preview("\ufeff" + HEADER + "2026-02-01;Gelir;Hizmet geliri;Satış;1234,50\r\n\r\n"
                            '15.03.2026;gider;KİRA;"Ofis; ""Mart""";₺10.000\r\n')
        self.assertEqual(rows, [
            {"line": 2, "record": SALE, "error": None, "duplicate": False},
            {"line": 4, "error": None, "duplicate": False, "record": {
                "type": "expense", "date": "2026-03-15", "category": "Kira", "description": 'Ofis; "Mart"',
                "cents": 1000000}},
        ])
        self.assertEqual(self.stored(), [])
        self.assertEqual(self.save([row["record"] for row in rows]), 2)
        self.assertEqual([(row["description"], row["cents"]) for row in self.stored()],
                         [('Ofis; "Mart"', 1000000), ("Satış", 123450)])

    def test_exported_file_can_be_read_back(self):
        for description in ("=1+1", "Satış; \"özel\"", "'tırnak", "-indirim"):
            self.ok(self.client.post("/api/transactions", json={**SALE, "description": description}), 201)
        text = self.client.get("/api/reports/transactions/export").get_data(as_text=True)
        before = self.stored()
        rows = self.preview(text)
        self.assertEqual({row["duplicate"] for row in rows}, {True})
        for record in before:
            self.assertEqual(self.client.delete(f"/api/transactions/{record.pop('id')}").status_code, 204)
        self.save([row["record"] for row in reversed(rows)])
        self.assertEqual([{**row, "id": None} for row in self.stored()], [{**row, "id": None} for row in before])

    def test_delimiters_column_order_and_header_names(self):
        for text in ("Tutar,Açıklama,Tür,Tarih,Kategori,Not\n\"1.234,50\",Satış,gelir,01/02/2026,Hizmet geliri,x\n",
                     "TARİH\tTÜR\tKATEGORİ\tAÇIKLAMA\tTUTAR\n1.2.2026\tGelir\tHizmet geliri\tSatış\t1234.5\n"):
            self.assertEqual([row["record"] for row in self.preview(text)], [SALE])

    def test_amounts(self):
        for text, cents in (("1.234,56", 123456), ("1234,5", 123450), ("1234.56", 123456), ("1.234", 123400),
                            ("1.234.567", 123456700), ("5", 500), ("0,01", 1), ("1.234,56 TL", 123456), ("₺ 7,00", 700)):
            with self.subTest(text):
                self.assertEqual(self.only(f"2026-02-01;Gelir;Hizmet geliri;X;{text}")["record"]["cents"], cents)
        for text in ("", "0", "-5", "1,234.56", "1,234", "12.34.56", "1.23,4", "on", "1e3", "٣", "9" * 5000, "999999999999"):
            with self.subTest(text[:12]):
                row = self.only(f"2026-02-01;Gelir;Hizmet geliri;X;{text}")
                self.assertIsNone(row["record"])
                self.assertIn("utar", row["error"])

    def test_currency_marks_around_the_amount(self):
        for text in ("₺5", "₺ 5", "₺   5", "5₺", "5 ₺", "5TL", "5   TL", "5 TRY", "₺ 5 TL", "₺\u00a05"):
            with self.subTest(text):
                self.assertEqual(parse_amount(text), 500)
        for text in ("₺", "TL", "₺₺5", "5 TL TL", "TL 5", "5 tl", "5 USD", "5 5"):
            with self.subTest(text):
                self.assertIsNone(parse_amount(text))

    def test_long_amount_cells_are_rejected_quickly(self):
        """Tek işlem çalıştığı için yavaş bir hücre bütün işletmeleri bekletirdi (#82)."""
        spaces = " " * 100_000
        for text in (f"1{spaces}x", f"₺{spaces}x", f"1{spaces}TLx", f"1{spaces}1 TL", "₺" * 100_000, "1" * 100_000):
            with self.subTest(text[:2] + text[-3:]):
                started = time.perf_counter()
                self.assertIsNone(parse_amount(text))
                self.assertLess(time.perf_counter() - started, 0.1)
        row = self.only(f"2026-02-01;Gelir;Hizmet geliri;X;1{spaces}x")
        self.assertIn("Tutar okunamadı", row["error"])

    def test_row_errors_do_not_hide_the_other_rows(self):
        rows = self.preview(HEADER + "31.02.2026;Gelir;Hizmet geliri;X;1\n2026-02-01;Transfer;Hizmet geliri;X;1\n"
                            "2026-02-01;Gelir;Kira;X;1\n2026-02-01;Gelir;Hizmet geliri;;1\n"
                            "2026-02-01;Gelir;Hizmet geliri\n2026-02-01;Gelir;Hizmet geliri;Satış;1234,50\n")
        for row, word in zip(rows, ("Tarih", "türü", "Kira", "Açıklama", "Açıklama")):
            self.assertIsNone(row["record"])
            self.assertIn(word, row["error"])
        self.assertEqual((rows[5]["line"], rows[5]["record"]), (7, SALE))

    def test_missing_category_uses_normalized_transaction_type(self):
        for text, label in (("GELİR", "gelir"), ("Gelir", "gelir"), ("gelir", "gelir"),
                            ("GİDER", "gider"), ("Gider", "gider"), ("gider", "gider")):
            with self.subTest(text):
                row = self.only(f"2026-02-01;{text};Yok;X;1")
                self.assertIsNone(row["record"])
                self.assertEqual(row["error"], f"“Yok” adlı {label} kategorisi yok.")

    def test_possible_duplicates(self):
        self.save([SALE])
        rows = self.preview(HEADER + "2026-02-01;Gelir;Ürün satışı;SATIŞ;1234,50\n2026-02-02;Gelir;Hizmet geliri;Satış;1234,50\n"
                            "2026-02-02;Gelir;Hizmet geliri;Satış;1234,50\n2026-02-01;Gelir;Hizmet geliri;Satış;1234,51\n")
        self.assertEqual([row["duplicate"] for row in rows], [True, False, True, False])
        self.assertEqual(self.save([rows[0]["record"]]), 1)  # kullanıcı isterse yine de aktarır

    def test_unusable_files(self):
        self.assertIn("boş", self.preview("", 400))
        self.assertIn("boş", self.preview(" \n;;\n", 400))
        self.assertIn("Tutar", self.preview("Tarih;Tür;Kategori;Açıklama\n", 400))
        self.assertIn("iki kez", self.preview("Tarih;Tür;Kategori;Açıklama;Tutar;Tutar (TL)\n", 400))
        self.assertIn("kayıt yok", self.preview(HEADER, 400))
        self.assertIn("5.000", self.preview(HEADER + "x;x;x;x;x\n" * 5001, 400))
        self.assertIn("büyük", self.preview("x" * 5_000_001, 400))
        self.assertEqual(len(self.preview(HEADER + "x;x;x;x;x\n" * 5000)), 5000)
        self.preview(HEADER + f'2026-02-01;Gelir;Hizmet geliri;"{"x" * 200_000}";1\n', 400)  # csv alan sınırı
        for body in ({}, {"csv": 5}, [], None):
            self.error(self.client.post("/api/imports/transactions/preview", json=body))

    def test_import_is_all_or_nothing(self):
        message = self.save([SALE, {**SALE, "category": "Yok"}], 400)
        self.assertTrue(message.startswith("2. kayıt: "), message)
        for records in ([], None, "x", {}, [5], [SALE] * 5001):
            self.save(records, 400)
        self.assertEqual(self.stored(), [])

    def test_other_business_and_session(self):
        self.save([SALE])
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("INSERT INTO businesses (id, name) VALUES (2, 'Diğer')")
            connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('diger', 'x', 2)")
            server.starter_categories(connection, 2)
            connection.commit()
        mine, self.client = self.client, server.app.test_client()
        self.preview_status = self.client.post("/api/imports/transactions/preview", json={"csv": HEADER}).status_code
        self.assertEqual(self.preview_status, 401)
        sign_in(self.client, 2)
        self.assertFalse(self.only("2026-02-01;Gelir;Hizmet geliri;Satış;1234,50")["duplicate"])
        self.save([SALE, SALE])
        self.client = mine
        self.assertEqual(len(self.stored()), 1)

    def test_invoice_payments_are_recognised_as_duplicates(self):
        invoice = self.create(line(10000, 20))
        self.pay(invoice["id"], 12000)
        text = self.client.get("/api/reports/transactions/export").get_data(as_text=True)
        self.assertEqual([row["duplicate"] for row in self.preview(text)], [True])


class CustomerImportTests(ImportCase):
    kind = "customers"

    def test_preview_and_import(self):
        rows = self.preview("Ad Soyad / Ünvan;E-posta;Telefon;Adres;Vergi Dairesi;Vergi No\n"
                            'Ayşe;ayse@example.com;0555;"Sokak 1\nAnkara";Çankaya;1234567890\nBora;;;;;\n')
        self.assertEqual([row["line"] for row in rows], [2, 4])
        self.assertEqual(rows[0]["record"], {
            "name": "Ayşe", "email": "ayse@example.com", "phone": "0555", "address": "Sokak 1\nAnkara",
            "tax_office": "Çankaya", "tax_number": "1234567890"})
        self.assertEqual(self.save([row["record"] for row in rows]), 2)
        added = {row["name"]: row for row in self.stored()}
        self.assertEqual({key: added["Ayşe"][key] for key in rows[0]["record"]}, rows[0]["record"])
        self.assertEqual(added["Bora"]["email"], "")

    def test_only_the_name_column_is_required(self):
        self.assertEqual(self.preview("Müşteri\nAyşe\n")[0]["record"]["name"], "Ayşe")
        self.assertIn("Ad", self.preview("E-posta;Telefon\na@example.com;5\n", 400))

    def test_errors_and_duplicates(self):
        self.save([{"name": "Işık Ltd", "email": "isik@example.com", "tax_number": "1234567890"}])
        rows = self.preview("Ad;E-posta;Vergi No\nışık LTD;;\nBaşka;ISIK@example.com;\nÜçüncü;;1234567890\n"
                            "Yeni;;\nyeni;;\nHatalı;adres;\nHatalı;;12\n;x@example.com;\n")
        self.assertEqual([row["duplicate"] for row in rows], [True, True, True, False, True, False, False, False])
        self.assertEqual([bool(row["error"]) for row in rows], [False] * 5 + [True] * 3)

    def test_import_is_all_or_nothing(self):
        before = self.stored()
        self.assertTrue(self.save([{"name": "A"}, {"name": ""}], 400).startswith("2. kayıt: "))
        self.assertEqual(self.stored(), before)


if __name__ == "__main__":
    unittest.main()
