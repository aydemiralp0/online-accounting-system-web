"""İşletme ve müşteri fatura bilgileri; faturanın kesildiği günkü tarafları saklaması (#56)."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.init_db import migrate_schema
import server
from tests.helpers import sign_in

SCHEMA = (ROOT_DIR / "database" / "schema.sql").read_text(encoding="utf-8")
BUSINESS = {"name": "Örnek Atölye Ltd.", "address": "Deneme Sokak No: 1\nKadıköy / İstanbul",
            "tax_office": "Kadıköy", "tax_number": "1234567890"}
CUSTOMER = {"name": "Örnek Müşteri A.Ş.", "email": "bilgi@example.com", "phone": "0212 000 00 00",
            "address": "Hayali Cadde No: 2\nÇankaya / Ankara", "tax_office": "Çankaya", "tax_number": "11111111111"}
NEW_BUSINESS = {"name": "Yeni Ünvan", "address": "Yeni adres", "tax_office": "Yeni daire", "tax_number": "2222222222"}
NEW_CUSTOMER = {"name": "Yeni Müşteri Adı", "email": "yeni@example.com", "phone": "555",
                "address": "Taşındı", "tax_office": "Başka", "tax_number": "3333333333"}
PREFIX = {"invoice_prefix": "FTR"}
EMPTY = {"address": "", "tax_office": "", "tax_number": ""}
TAX_NUMBER_ERROR = "Vergi numarası 10, T.C. kimlik numarası 11 haneli olmalıdır."


class BillingCase(unittest.TestCase):
    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(os.remove, path)
        self.path = server.DB_PATH = Path(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(SCHEMA)
            self.add_businesses(connection)
            connection.commit()
        server.app.config["TESTING"] = True
        self.client, self.other = server.app.test_client(), server.app.test_client()
        sign_in(self.client, 1)
        sign_in(self.other, 2)

    @staticmethod
    def add_businesses(connection):
        for number in (1, 2):
            connection.execute("INSERT INTO businesses (id, name) VALUES (?, ?)", (number, f"İşletme {number}"))
            connection.execute(
                "INSERT INTO users (username, password_hash, business_id, session_key) VALUES (?, 'x', ?, 'anahtar')",
                (f"user{number}", number))
            server.starter_categories(connection, number)

    def rows(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as connection:
            return connection.execute(sql, params).fetchall()

    def execute(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(sql, params)
            connection.commit()

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.data[:300])
        return response.get_json()

    def error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.data[:300])
        self.assertEqual(list(response.get_json()), ["error"])
        return response.get_json()["error"]

    def add_customer(self, **changes):
        return self.ok(self.client.post("/api/customers", json={**CUSTOMER, **changes}), 201)

    def invoice_body(self, customer_id):
        return {"customer_id": customer_id, "issue_date": "2026-01-01",
                "due_date": "2026-01-31", "items": [{"description": "Hizmet", "quantity_milli": 1000, "unit_amount_cents": 1000, "vat_rate": 0}]}

    def add_invoice(self, customer_id):
        return self.ok(self.client.post("/api/invoices", json=self.invoice_body(customer_id)), 201)

    def parties(self, invoice_id):
        invoice = self.ok(self.client.get(f"/api/invoices/{invoice_id}"))
        return invoice["seller"], invoice["customer"]


class BusinessApiTests(BillingCase):
    def test_new_business_has_empty_details(self):
        self.assertEqual(self.ok(self.client.get("/api/business")), {"name": "İşletme 1", **EMPTY, **PREFIX})

    def test_details_are_saved_for_the_own_business_only(self):
        self.assertEqual(self.ok(self.client.put("/api/business", json=BUSINESS)), {**BUSINESS, **PREFIX})
        self.assertEqual(self.ok(self.client.get("/api/business")), {**BUSINESS, **PREFIX})
        self.assertEqual(self.ok(self.other.get("/api/business")), {"name": "İşletme 2", **EMPTY, **PREFIX})
        self.assertEqual(self.ok(self.client.get("/api/auth/me"))["business_name"], BUSINESS["name"])

    def test_the_business_cannot_be_chosen_in_the_request(self):
        self.ok(self.client.put("/api/business?id=2", json={**BUSINESS, "id": 2, "business_id": 2}))
        self.assertEqual(self.ok(self.other.get("/api/business"))["name"], "İşletme 2")

    def test_missing_optional_fields_are_cleared(self):
        for body in ({"name": "Ad"}, {"name": "Ad", **EMPTY}, {"name": "Ad", **dict.fromkeys(EMPTY)}):
            with self.subTest(body=body):
                self.ok(self.client.put("/api/business", json=BUSINESS))
                self.assertEqual(self.ok(self.client.put("/api/business", json=body)), {"name": "Ad", **EMPTY, **PREFIX})
                self.assertEqual(self.ok(self.client.get("/api/business")), {"name": "Ad", **EMPTY, **PREFIX})

    def test_session_is_required(self):
        client = server.app.test_client()
        self.assertEqual(self.error(client.get("/api/business"), 401), "Oturum açmanız gerekiyor.")
        self.assertEqual(self.error(client.put("/api/business", json=BUSINESS), 401), "Oturum açmanız gerekiyor.")
        self.assertEqual(self.rows("SELECT name FROM businesses WHERE id = 1"), [("İşletme 1",)])

    def test_name_rules(self):
        for name in (None, "", "   ", 5, ["Ad"], "a" * 101, "İki\nsatır", "Ad\n", "Sekme\tli", "A\u2028B", "A\x85B"):
            with self.subTest(name=name):
                self.assertIn("İşletme adı", self.error(self.client.put("/api/business", json={**BUSINESS, "name": name})))
        self.assertIn("İşletme adı", self.error(self.client.put("/api/business", json={"address": "Adres"})))
        for body in (None, [], "ad", 1):
            self.assertEqual(self.error(self.client.put("/api/business", json=body)), "İstek gövdesi geçersiz.")
        self.assertEqual(self.ok(self.client.get("/api/business"))["name"], "İşletme 1")
        self.assertEqual(self.ok(self.client.put("/api/business", json={"name": f"  {'Ş' * 100} "}))["name"], "Ş" * 100)


class DetailRuleTests(BillingCase):
    """Aynı kurallar işletmede, müşteri eklemede ve müşteri güncellemede geçerlidir."""

    def setUp(self):
        super().setUp()
        self.customer_id = self.add_customer()["id"]

    def send(self, field, value):
        for method, url, body, status in (
                ("PUT", "/api/business", BUSINESS, 200),
                ("PUT", f"/api/customers/{self.customer_id}", CUSTOMER, 200),
                ("POST", "/api/customers", CUSTOMER, 201)):
            with self.subTest(method=method, url=url, field=field, value=value):
                yield self.client.open(url, method=method, json={**body, field: value}), status

    def accepts(self, field, value, stored):
        for response, status in self.send(field, value):
            self.assertEqual(self.ok(response, status)[field], stored)

    def rejects(self, field, value, message):
        before = self.rows("SELECT * FROM businesses"), self.rows("SELECT * FROM customers")
        for response, _ in self.send(field, value):
            self.assertIn(message, self.error(response))
        self.assertEqual((self.rows("SELECT * FROM businesses"), self.rows("SELECT * FROM customers")), before)

    def test_address(self):
        self.accepts("address", " Bir\r\nİki\nÜç ", "Bir\nİki\nÜç")
        self.accepts("address", "1\n2\n3\n4\n5\n", "1\n2\n3\n4\n5")
        self.accepts("address", " \r\n ", "")
        self.accepts("address", "ğ" * 300, "ğ" * 300)
        self.accepts("address", "a\r\n" * 4 + "b" * 292, "a\n" * 4 + "b" * 292)  # \r\n tek karakter sayılır
        self.rejects("address", "a" * 301, "en fazla 300 karakter")
        self.rejects("address", "1\n2\n3\n4\n5\n6", "en fazla 5 satır")
        for bad in ("a\tb", "a\rb", "a\x0bb", "a\x7fb", "a\x85b", "a\u2028b", "a\u2029b", "adres\t"):
            self.rejects("address", bad, "kontrol karakteri")
        for bad in (5, ["a"], {"a": 1}, True, 0, False, []):
            self.rejects("address", bad, "Adres metin olmalıdır.")

    def test_tax_office(self):
        self.accepts("tax_office", "  Büyük Mükellefler ", "Büyük Mükellefler")
        self.accepts("tax_office", "İ" * 60, "İ" * 60)
        self.accepts("tax_office", "   ", "")
        self.rejects("tax_office", "a" * 61, "en fazla 60 karakter")
        for bad in ("a\nb", "a\r\nb", "a\tb", "a\x1f", "a\u2028b", "a\n"):
            self.rejects("tax_office", bad, "kontrol karakteri")
        self.rejects("tax_office", 5, "Vergi dairesi metin olmalıdır.")

    def test_tax_number(self):
        self.accepts("tax_number", "0123456789", "0123456789")
        self.accepts("tax_number", " 123 456 78 90 ", "1234567890")
        self.accepts("tax_number", "111\u00a01111 1111", "11111111111")
        self.accepts("tax_number", "  ", "")
        for bad in ("123456789", "123456789012", "12345678a0", "123-456-7890", "１２３４５６７８９０", "١٢٣٤٥٦٧٨٩٠",
                    "+1234567890", "12345678.0"):
            self.rejects("tax_number", bad, TAX_NUMBER_ERROR)
        for bad in (1234567890, True, ["1234567890"]):
            self.rejects("tax_number", bad, "metin olmalıdır")

    def test_tax_numbers_are_not_logged_or_echoed(self):
        with self.assertLogs(server.app.logger, "ERROR") as logs, \
                mock.patch.object(server, "as_customer", side_effect=RuntimeError("hata")):
            self.assertEqual(self.client.post("/api/customers", json=CUSTOMER).status_code, 500)
        self.assertNotIn(CUSTOMER["tax_number"], "\n".join(logs.output))
        self.assertNotIn("98765", self.error(self.client.put("/api/business", json={**BUSINESS, "tax_number": "98765"})))


class CustomerDetailTests(BillingCase):
    def test_every_answer_holds_the_details_except_options(self):
        customer = self.add_customer()
        self.assertEqual({key: customer[key] for key in CUSTOMER}, CUSTOMER)
        self.assertEqual(self.ok(self.client.get(f"/api/customers/{customer['id']}")), customer)
        self.assertEqual(self.ok(self.client.get("/api/customers")), [customer])
        self.assertEqual(self.ok(self.client.get("/api/customers?limit=5"))["items"], [customer])
        self.assertEqual(self.ok(self.client.get("/api/customers/options")),
                         [{"id": customer["id"], "name": CUSTOMER["name"]}])
        changed = self.ok(self.client.put(f"/api/customers/{customer['id']}", json=NEW_CUSTOMER))
        self.assertEqual(changed, {**customer, **NEW_CUSTOMER, "updated_by": customer["created_by"]})

    def test_missing_fields_are_empty(self):
        customer = self.ok(self.client.post("/api/customers", json={"name": "Yalnız ad"}), 201)
        self.assertEqual({key: customer[key] for key in EMPTY}, EMPTY)
        customer = self.add_customer()
        customer = self.ok(self.client.put(f"/api/customers/{customer['id']}", json={"name": "Ad"}))
        self.assertEqual({key: customer[key] for key in EMPTY}, EMPTY)

    def test_other_business_cannot_read_or_change_them(self):
        url = f"/api/customers/{self.add_customer()['id']}"
        self.error(self.other.get(url), 404)
        self.error(self.other.put(url, json=NEW_CUSTOMER), 404)
        self.assertEqual(self.ok(self.client.get(url))["tax_number"], CUSTOMER["tax_number"])


class InvoicePartyTests(BillingCase):
    def setUp(self):
        super().setUp()
        self.ok(self.client.put("/api/business", json=BUSINESS))
        self.customer_id = self.add_customer()["id"]

    def change_everything(self):
        self.ok(self.client.put("/api/business", json=NEW_BUSINESS))
        self.ok(self.client.put(f"/api/customers/{self.customer_id}", json=NEW_CUSTOMER))

    def test_invoice_keeps_the_details_of_the_day_it_was_issued(self):
        invoice = self.add_invoice(self.customer_id)
        self.assertEqual((invoice["seller"], invoice["customer"]), (BUSINESS, CUSTOMER))
        self.change_everything()
        self.assertEqual(self.parties(invoice["id"]), (BUSINESS, CUSTOMER))
        # Mevcut alanlar, liste, arama ve CSV müşterinin güncel adını kullanır.
        detail = self.ok(self.client.get(f"/api/invoices/{invoice['id']}"))
        self.assertEqual((detail["customer_name"], detail["customer_email"]), ("Yeni Müşteri Adı", "yeni@example.com"))
        (listed,) = self.ok(self.client.get("/api/invoices?q=yeni müşteri"))
        self.assertEqual(listed["customer_name"], "Yeni Müşteri Adı")
        self.assertNotIn("seller", listed)
        self.assertNotIn("customer", listed)
        self.assertEqual(self.ok(self.client.get("/api/invoices?q=örnek müşteri")), [])
        csv = self.client.get("/api/reports/invoices/export").get_data(as_text=True)
        self.assertIn("Yeni Müşteri Adı", csv)

    def test_details_that_were_empty_stay_empty(self):
        self.ok(self.client.put("/api/business", json={"name": "Boş"}))
        customer_id = self.ok(self.client.post("/api/customers", json={"name": "Boş müşteri"}), 201)["id"]
        invoice_id = self.add_invoice(customer_id)["id"]
        self.ok(self.client.put(f"/api/customers/{customer_id}", json=NEW_CUSTOMER))
        self.ok(self.client.put("/api/business", json=NEW_BUSINESS))
        self.assertEqual(self.parties(invoice_id), (
            {"name": "Boş", **EMPTY}, {"name": "Boş müşteri", "email": "", "phone": "", **EMPTY}))

    def test_editing_the_invoice_renews_the_details(self):
        invoice_id = self.add_invoice(self.customer_id)["id"]
        self.change_everything()
        edited = self.ok(self.client.put(f"/api/invoices/{invoice_id}", json=self.invoice_body(self.customer_id)))
        self.assertEqual((edited["seller"], edited["customer"]), (NEW_BUSINESS, NEW_CUSTOMER))
        self.assertEqual(self.parties(invoice_id), (NEW_BUSINESS, NEW_CUSTOMER))
        second = self.add_customer(name="İkinci")
        self.ok(self.client.put(f"/api/invoices/{invoice_id}", json=self.invoice_body(second["id"])))
        self.assertEqual(self.parties(invoice_id)[1], {**CUSTOMER, "name": "İkinci"})
        self.assertEqual(self.rows("SELECT COUNT(*) FROM invoice_parties"), [(1,)])

    def test_rejected_edits_payments_and_cancelling_keep_the_details(self):
        paid, cancelled = (self.add_invoice(self.customer_id)["id"] for _ in range(2))
        self.change_everything()
        self.ok(self.client.put(f"/api/invoices/{paid}", json=self.invoice_body(999)), 404)
        payment = self.ok(self.client.post(f"/api/invoices/{paid}/payments", json={
            "amount_cents": 100, "payment_date": "2026-01-02"}), 201)
        self.ok(self.client.post(f"/api/invoices/{cancelled}/cancel"))
        for invoice_id in (paid, cancelled):
            self.error(self.client.put(f"/api/invoices/{invoice_id}", json=self.invoice_body(self.customer_id)))
            self.assertEqual(self.parties(invoice_id), (BUSINESS, CUSTOMER))
        self.ok(self.client.delete(f"/api/invoices/{paid}/payments/{payment['payment_id']}"))
        self.assertEqual(self.parties(paid), (BUSINESS, CUSTOMER))

    def test_old_invoice_shows_current_details_until_it_is_edited(self):
        invoice_id = self.add_invoice(self.customer_id)["id"]
        self.execute("DELETE FROM invoice_parties")
        self.assertEqual(self.parties(invoice_id), (BUSINESS, CUSTOMER))
        self.change_everything()
        self.assertEqual(self.parties(invoice_id), (NEW_BUSINESS, NEW_CUSTOMER))
        self.assertEqual(self.rows("SELECT * FROM invoice_parties"), [], "okumak bilgi saklamamalı")
        self.ok(self.client.put(f"/api/invoices/{invoice_id}", json=self.invoice_body(self.customer_id)))
        self.ok(self.client.put("/api/business", json=BUSINESS))
        self.assertEqual(self.parties(invoice_id), (NEW_BUSINESS, NEW_CUSTOMER))

    def test_deleting_the_invoice_deletes_its_details(self):
        first, second = (self.add_invoice(self.customer_id)["id"] for _ in range(2))
        self.assertEqual(self.client.delete(f"/api/invoices/{second}").status_code, 204)
        self.assertEqual(self.rows("SELECT invoice_id FROM invoice_parties"), [(first,)])
        self.change_everything()
        third = self.add_invoice(self.customer_id)["id"]
        self.assertNotIn(third, (first, second))
        self.assertEqual(self.parties(third), (NEW_BUSINESS, NEW_CUSTOMER))

    def test_invoice_is_not_saved_without_its_details(self):
        self.execute("CREATE TRIGGER engel BEFORE INSERT ON invoice_parties BEGIN SELECT RAISE(ABORT, 'engel'); END")
        with self.assertLogs(server.app.logger, "ERROR"):
            res = self.client.post("/api/invoices", json=self.invoice_body(self.customer_id))
        self.assertEqual(res.status_code, 500)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM invoices") + self.rows("SELECT COUNT(*) FROM invoice_items"),
                         [(0,), (0,)])

    def test_other_business_cannot_see_the_details(self):
        invoice_id = self.add_invoice(self.customer_id)["id"]
        for url in (f"/api/invoices/{invoice_id}", f"/api/reports/invoices/{invoice_id}/pdf"):
            self.assertEqual(self.error(self.other.get(url), 404), "Fatura bulunamadı.")


class MigrationTests(BillingCase):
    """#56'dan önceki şemayla açılmış bir veritabanının güncellenmesi."""

    TABLES = ("businesses", "users", "categories", "transactions", "customers", "invoices", "invoice_items",
              "invoice_payments")

    def setUp(self):
        super().setUp()
        self.customer_id = self.ok(self.client.post("/api/customers", json={"name": "Eski müşteri"}), 201)["id"]
        self.invoice_id = self.add_invoice(self.customer_id)["id"]
        self.ok(self.client.post(f"/api/invoices/{self.invoice_id}/payments", json={
            "amount_cents": 100, "payment_date": "2026-01-02"}), 201)
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("DROP TABLE invoice_parties")
            for table in ("businesses", "customers"):
                for column in EMPTY:
                    connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            connection.commit()
            self.old_columns = {table: self.columns(connection, table) for table in self.TABLES}
        self.before = self.dump()

    @staticmethod
    def columns(connection, table):
        return [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]

    def dump(self):
        """Eski sütunlardaki bütün kayıtlar."""
        return {table: self.rows(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id")
                for table, columns in self.old_columns.items()}

    def test_records_are_unchanged_and_old_invoices_use_current_details(self):
        for _ in range(2):
            server.ensure_database_schema()
            self.assertEqual(self.dump(), self.before)
            self.assertEqual(self.rows("SELECT * FROM invoice_parties"), [])
        self.assertEqual(self.ok(self.client.get("/api/business")), {"name": "İşletme 1", **EMPTY, **PREFIX})
        self.assertEqual(self.parties(self.invoice_id), (
            {"name": "İşletme 1", **EMPTY}, {"name": "Eski müşteri", "email": "", "phone": "", **EMPTY}))
        self.ok(self.client.put("/api/business", json=BUSINESS))
        self.ok(self.client.put(f"/api/customers/{self.customer_id}", json=CUSTOMER))
        self.assertEqual(self.parties(self.invoice_id), (BUSINESS, CUSTOMER))
        new_id = self.add_invoice(self.customer_id)["id"]
        server.ensure_database_schema()
        self.ok(self.client.put("/api/business", json=NEW_BUSINESS))
        self.assertEqual(self.parties(new_id), (BUSINESS, CUSTOMER))

    def test_interrupted_migration_is_completed(self):
        self.execute("ALTER TABLE businesses ADD COLUMN address TEXT NOT NULL DEFAULT ''")
        server.ensure_database_schema()
        self.assertEqual(self.dump(), self.before)
        self.assertEqual(self.ok(self.client.put("/api/business", json=BUSINESS)), {**BUSINESS, **PREFIX})

    def test_result_equals_a_new_database(self):
        server.ensure_database_schema()
        with closing(sqlite3.connect(self.path)) as old, closing(sqlite3.connect(":memory:")) as new:
            new.executescript(SCHEMA)
            for table in (*self.TABLES, "invoice_parties"):
                with self.subTest(table):
                    # (ad, tür, NOT NULL, varsayılan, birincil anahtar); eklenen sütunlar sona gelir
                    described = [sorted(row[1:] for row in connection.execute(f"PRAGMA table_info({table})"))
                                 for connection in (old, new)]
                    self.assertEqual(*described)
                    self.assertTrue(described[0])
                    self.assertEqual(*(connection.execute(f"PRAGMA foreign_key_list({table})").fetchall()
                                       for connection in (old, new)))
            before = list(new.iterdump())
            migrate_schema(new)
            self.assertEqual(list(new.iterdump()), before)


if __name__ == "__main__":
    unittest.main()
