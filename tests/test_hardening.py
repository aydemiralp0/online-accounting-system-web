"""Tests for: KDV (vat_rate), tahsilat silme, kilitli gelir kayıtları,
gecikmiş filtresi, /api/auth/me ve gizli anahtar yükleme."""

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import server
from database.init_db import hash_password, migrate_schema

SCHEMA_PATH = ROOT_DIR / "database" / "schema.sql"


class BaseCase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        server.DB_PATH = Path(self.db_path)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            self.biz_id = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Güneş Ticaret",)).lastrowid
            self.other_biz_id = conn.execute("INSERT INTO businesses (name) VALUES (?)", ("Başka İşletme",)).lastrowid
            for biz, name in ((self.biz_id, "ali"), (self.other_biz_id, "veli")):
                conn.execute(
                    "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                    (name, hash_password("pass1234"), biz),
                )
                server.starter_categories(conn, biz)
            self.customer_id = conn.execute(
                "INSERT INTO customers (business_id, name) VALUES (?, ?)", (self.biz_id, "Müşteri A.Ş.")
            ).lastrowid
            conn.commit()
        finally:
            conn.close()
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()
        self.login(self.client, self.biz_id, "ali")

    def tearDown(self):
        try:
            os.remove(self.db_path)
        except OSError:
            pass

    @staticmethod
    def login(client, business_id, username):
        with client.session_transaction() as sess:
            sess["business_id"] = business_id
            sess["user_id"] = 1
            sess["username"] = username

    def make_invoice(self, number="FTR-1", unit=10000, qty=2, vat_rate=None, issue=None, due=None):
        today = date.today()
        payload = {
            "customer_id": self.customer_id,
            "invoice_number": number,
            "issue_date": (issue or today).isoformat(),
            "due_date": (due or today + timedelta(days=30)).isoformat(),
            "items": [{"description": "Hizmet", "quantity": qty, "unit_amount_cents": unit}],
        }
        if vat_rate is not None:
            payload["vat_rate"] = vat_rate
        return self.client.post("/api/invoices", json=payload)


class VatTests(BaseCase):
    def test_vat_is_calculated_and_stored_on_invoice(self):
        res = self.make_invoice(unit=10000, qty=2, vat_rate=20)
        self.assertEqual(res.status_code, 201)
        data = res.get_json()
        self.assertEqual(data["subtotal_cents"], 20000)
        self.assertEqual(data["vat_rate"], 20)
        self.assertEqual(data["vat_cents"], 4000)
        self.assertEqual(data["total_cents"], 24000)
        self.assertEqual(len(data["items"]), 1, "KDV artık ayrı bir fatura kalemi olmamalı")

    def test_default_is_no_vat(self):
        data = self.make_invoice(vat_rate=None).get_json()
        self.assertEqual((data["vat_rate"], data["vat_cents"], data["total_cents"]), (0, 0, 20000))

    def test_vat_rounds_half_up_in_whole_kurus(self):
        # 1050 kuruş × %1 = 10,5 → 11
        data = self.make_invoice(unit=1050, qty=1, vat_rate=1).get_json()
        self.assertEqual(data["vat_cents"], 11)
        self.assertEqual(data["total_cents"], 1061)

    def test_invalid_vat_rates_are_rejected(self):
        for bad in (18, -1, 5, "20", 20.0, True):
            res = self.make_invoice(number=f"X-{bad}", vat_rate=bad)
            self.assertEqual(res.status_code, 400, f"vat_rate={bad!r}")

    def test_payments_are_limited_by_total_including_vat(self):
        invoice = self.make_invoice(unit=10000, qty=1, vat_rate=20).get_json()  # toplam 12000
        url = f"/api/invoices/{invoice['id']}/payments"
        today = date.today().isoformat()
        self.assertEqual(self.client.post(url, json={"amount_cents": 12001, "payment_date": today}).status_code, 400)
        res = self.client.post(url, json={"amount_cents": 12000, "payment_date": today})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["invoice_status"], "paid")

    def test_update_can_change_vat_and_detail_exposes_it(self):
        invoice = self.make_invoice(unit=10000, qty=1, vat_rate=10).get_json()
        payload = {
            "customer_id": self.customer_id, "invoice_number": "FTR-1",
            "issue_date": invoice["issue_date"], "due_date": invoice["due_date"],
            "items": [{"description": "Hizmet", "quantity": 1, "unit_amount_cents": 10000}],
            "vat_rate": 20,
        }
        res = self.client.put(f"/api/invoices/{invoice['id']}", json=payload)
        self.assertEqual(res.status_code, 200)
        detail = self.client.get(f"/api/invoices/{invoice['id']}").get_json()
        self.assertEqual((detail["vat_rate"], detail["total_cents"]), (20, 12000))

    def test_dashboard_receivables_include_vat(self):
        self.make_invoice(unit=10000, qty=1, vat_rate=20)
        cards = self.client.get("/api/dashboard/summary").get_json()["cards"]
        self.assertEqual(cards["pending_receivables_cents"], 12000)

    def test_invoice_pdf_with_vat(self):
        invoice = self.make_invoice(vat_rate=20).get_json()
        res = self.client.get(f"/api/reports/invoices/{invoice['id']}/pdf")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data.startswith(b"%PDF-"))

    def test_oversized_subtotal_is_rejected(self):
        res = self.make_invoice(unit=99_999_999_999, qty=100_000)
        self.assertEqual(res.status_code, 400)


class LegacyMigrationTests(unittest.TestCase):
    def _legacy_db(self):
        """Eski şema: vat_rate yok, KDV ayrı bir kalem."""
        schema = SCHEMA_PATH.read_text(encoding="utf-8").replace(
            "    vat_rate INTEGER NOT NULL DEFAULT 0 CHECK (vat_rate IN (0, 1, 10, 20)),\n", ""
        )
        self.assertNotIn("vat_rate", schema)
        conn = sqlite3.connect(":memory:")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(schema)
        biz = conn.execute("INSERT INTO businesses (name) VALUES ('B')").lastrowid
        cust = conn.execute("INSERT INTO customers (business_id, name) VALUES (?, 'C')", (biz,)).lastrowid

        def invoice(number, items):
            inv = conn.execute(
                "INSERT INTO invoices (business_id, customer_id, invoice_number, issue_date, due_date) "
                "VALUES (?, ?, ?, '2026-01-01', '2026-02-01')", (biz, cust, number)).lastrowid
            conn.executemany(
                "INSERT INTO invoice_items (invoice_id, description, quantity, unit_amount_cents) VALUES (?, ?, ?, ?)",
                [(inv, *it) for it in items])
            return inv

        self.legacy_ok = invoice("A", [("Hizmet", 2, 10000), ("KDV (%20)", 1, 4000)])
        self.user_typed = invoice("B", [("Hizmet", 1, 10000), ("KDV (%20)", 1, 777)])   # tutar uyuşmuyor
        self.plain = invoice("C", [("Hizmet", 1, 5000)])
        return conn

    def test_legacy_vat_lines_are_converted_without_changing_totals(self):
        conn = self._legacy_db()
        migrate_schema(conn)
        row = conn.execute("SELECT vat_rate FROM invoices WHERE id = ?", (self.legacy_ok,)).fetchone()
        self.assertEqual(row[0], 20)
        descriptions = [r[0] for r in conn.execute(
            "SELECT description FROM invoice_items WHERE invoice_id = ?", (self.legacy_ok,))]
        self.assertEqual(descriptions, ["Hizmet"])
        # Eski toplam 24.000 = yeni (20.000 + %20 KDV)
        subtotal = conn.execute(
            "SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = ?",
            (self.legacy_ok,)).fetchone()[0]
        self.assertEqual(subtotal + (subtotal * 20 + 50) // 100, 24000)

    def test_user_typed_lookalike_and_plain_invoices_are_untouched(self):
        conn = self._legacy_db()
        migrate_schema(conn)
        self.assertEqual(conn.execute("SELECT vat_rate FROM invoices WHERE id = ?", (self.user_typed,)).fetchone()[0], 0)
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM invoice_items WHERE invoice_id = ?", (self.user_typed,)).fetchone()[0], 2)
        self.assertEqual(conn.execute("SELECT vat_rate FROM invoices WHERE id = ?", (self.plain,)).fetchone()[0], 0)

    def test_migration_is_idempotent(self):
        conn = self._legacy_db()
        migrate_schema(conn)
        migrate_schema(conn)
        self.assertEqual(conn.execute("SELECT vat_rate FROM invoices WHERE id = ?", (self.legacy_ok,)).fetchone()[0], 20)


class PaymentDeletionTests(BaseCase):
    def _pay(self, invoice_id, cents):
        res = self.client.post(
            f"/api/invoices/{invoice_id}/payments",
            json={"amount_cents": cents, "payment_date": date.today().isoformat()},
        )
        self.assertEqual(res.status_code, 201)
        return res.get_json()

    def test_deleting_payment_removes_income_and_reopens_invoice(self):
        invoice = self.make_invoice(unit=10000, qty=1).get_json()
        pay = self._pay(invoice["id"], 10000)
        self.assertEqual(self.client.get(f"/api/invoices/{invoice['id']}").get_json()["status"], "paid")

        res = self.client.delete(f"/api/invoices/{invoice['id']}/payments/{pay['payment_id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["invoice_status"], "unpaid")
        detail = self.client.get(f"/api/invoices/{invoice['id']}").get_json()
        self.assertEqual((detail["status"], detail["paid_cents"], detail["payments"]), ("unpaid", 0, []))
        self.assertEqual(self.client.get("/api/transactions").get_json(), [])

    def test_partial_status_after_deleting_one_of_two_payments(self):
        invoice = self.make_invoice(unit=10000, qty=1).get_json()
        first = self._pay(invoice["id"], 4000)
        self._pay(invoice["id"], 6000)
        self.client.delete(f"/api/invoices/{invoice['id']}/payments/{first['payment_id']}")
        detail = self.client.get(f"/api/invoices/{invoice['id']}").get_json()
        self.assertEqual((detail["status"], detail["paid_cents"]), ("partially_paid", 6000))

    def test_unknown_or_foreign_payment_returns_404(self):
        invoice = self.make_invoice().get_json()
        pay = self._pay(invoice["id"], 1000)
        url = f"/api/invoices/{invoice['id']}/payments/{pay['payment_id']}"
        self.assertEqual(self.client.delete(f"/api/invoices/{invoice['id']}/payments/9999").status_code, 404)
        stranger = server.app.test_client()
        self.login(stranger, self.other_biz_id, "veli")
        self.assertEqual(stranger.delete(url).status_code, 404)
        self.assertEqual(len(self.client.get("/api/transactions").get_json()), 1)

    def test_requires_login(self):
        res = server.app.test_client().delete("/api/invoices/1/payments/1")
        self.assertEqual(res.status_code, 401)


class LockedTransactionTests(BaseCase):
    def setUp(self):
        super().setUp()
        invoice = self.make_invoice(unit=10000, qty=1).get_json()
        self.invoice_id = invoice["id"]
        self.client.post(
            f"/api/invoices/{self.invoice_id}/payments",
            json={"amount_cents": 10000, "payment_date": date.today().isoformat()},
        )
        self.client.post("/api/transactions", json={
            "type": "expense", "cents": 500, "date": date.today().isoformat(),
            "category": "Kira", "description": "Normal gider"})
        rows = self.client.get("/api/transactions").get_json()
        self.linked = next(r for r in rows if r.get("invoice_id"))
        self.normal = next(r for r in rows if not r.get("invoice_id"))

    def test_list_marks_payment_generated_income(self):
        self.assertEqual(self.linked["invoice_id"], self.invoice_id)
        self.assertNotIn("invoice_id", self.normal)

    def test_linked_income_cannot_be_deleted_or_edited(self):
        url = f"/api/transactions/{self.linked['id']}"
        self.assertEqual(self.client.delete(url).status_code, 409)
        res = self.client.put(url, json={
            "type": "income", "cents": 1, "date": date.today().isoformat(),
            "category": "Hizmet geliri", "description": "değiştirildi"})
        self.assertEqual(res.status_code, 409)
        still = next(r for r in self.client.get("/api/transactions").get_json() if r["id"] == self.linked["id"])
        self.assertEqual(still["cents"], 10000)

    def test_normal_records_remain_editable_and_deletable(self):
        url = f"/api/transactions/{self.normal['id']}"
        res = self.client.put(url, json={
            "type": "expense", "cents": 900, "date": date.today().isoformat(),
            "category": "Kira", "description": "Güncel"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)


class OverdueFilterTests(BaseCase):
    def setUp(self):
        super().setUp()
        today = date.today()
        past, future = today - timedelta(days=10), today + timedelta(days=10)
        self.overdue = self.make_invoice("OD-1", issue=past - timedelta(days=30), due=past).get_json()
        self.current = self.make_invoice("OK-1", due=future).get_json()
        paid_late = self.make_invoice("PD-1", unit=1000, qty=1, issue=past - timedelta(days=30), due=past).get_json()
        self.client.post(f"/api/invoices/{paid_late['id']}/payments",
                         json={"amount_cents": 1000, "payment_date": today.isoformat()})

    def test_overdue_filter_returns_only_late_unpaid_invoices(self):
        rows = self.client.get("/api/invoices?status=overdue").get_json()
        self.assertEqual([r["invoice_number"] for r in rows], ["OD-1"])
        self.assertTrue(all(r["is_overdue"] for r in rows))

    def test_partially_paid_late_invoice_counts_as_overdue(self):
        self.client.post(f"/api/invoices/{self.overdue['id']}/payments",
                         json={"amount_cents": 100, "payment_date": date.today().isoformat()})
        rows = self.client.get("/api/invoices?status=overdue").get_json()
        self.assertEqual([r["invoice_number"] for r in rows], ["OD-1"])

    def test_other_filters_and_validation(self):
        self.assertEqual(len(self.client.get("/api/invoices?status=paid").get_json()), 1)
        self.assertEqual(len(self.client.get("/api/invoices?status=unpaid").get_json()), 2)
        self.assertEqual(self.client.get("/api/invoices?status=bogus").status_code, 400)


class ProfileTests(BaseCase):
    def test_me_returns_the_users_own_business(self):
        data = self.client.get("/api/auth/me").get_json()
        self.assertEqual((data["username"], data["business_name"]), ("ali", "Güneş Ticaret"))
        other = server.app.test_client()
        self.login(other, self.other_biz_id, "veli")
        self.assertEqual(other.get("/api/auth/me").get_json()["business_name"], "Başka İşletme")

    def test_me_requires_login(self):
        self.assertEqual(server.app.test_client().get("/api/auth/me").status_code, 401)


class SecretKeyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.key_file = Path(self.tmp.name) / "sub" / ".secret_key"

    def tearDown(self):
        self.tmp.cleanup()

    def test_environment_value_wins(self):
        key = server.load_secret_key({"HESAP_SECRET_KEY": "x" * 40}, self.key_file)
        self.assertEqual(key, "x" * 40)
        self.assertFalse(self.key_file.exists())

    def test_placeholder_is_never_used_as_a_key(self):
        key = server.load_secret_key({"HESAP_SECRET_KEY": server.SECRET_KEY_PLACEHOLDER}, self.key_file)
        self.assertNotEqual(key, server.SECRET_KEY_PLACEHOLDER)
        self.assertGreaterEqual(len(key), 32)

    def test_random_key_is_generated_once_and_persisted(self):
        first = server.load_secret_key({}, self.key_file)
        second = server.load_secret_key({}, self.key_file)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 32)
        self.assertNotIn("local-development-key", first)
        if os.name == "posix":
            self.assertEqual(self.key_file.stat().st_mode & 0o777, 0o600)

    def test_production_requires_explicit_key(self):
        with self.assertRaises(RuntimeError):
            server.load_secret_key({"HESAP_HTTPS": "1"}, self.key_file)
        self.assertEqual(server.load_secret_key({"HESAP_HTTPS": "1", "HESAP_SECRET_KEY": "k" * 32}, self.key_file), "k" * 32)

    def test_unwritable_location_falls_back_to_in_memory_key(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x")
        key = server.load_secret_key({}, blocker / "nested" / ".secret_key")
        self.assertGreaterEqual(len(key), 32)

    def test_dotenv_loader_does_not_override_existing_variables(self):
        env_file = Path(self.tmp.name) / ".env"
        env_file.write_text('# yorum\nHESAP_TEST_A="from-file"\nHESAP_TEST_B=keep-me\n', encoding="utf-8")
        os.environ["HESAP_TEST_B"] = "already-set"
        try:
            server.load_dotenv(env_file)
            self.assertEqual(os.environ["HESAP_TEST_A"], "from-file")
            self.assertEqual(os.environ["HESAP_TEST_B"], "already-set")
        finally:
            os.environ.pop("HESAP_TEST_A", None)
            os.environ.pop("HESAP_TEST_B", None)

    def test_app_uses_a_generated_key_not_the_old_default(self):
        self.assertNotEqual(server.app.secret_key, "local-development-key-change-before-deployment")


if __name__ == "__main__":
    unittest.main()
