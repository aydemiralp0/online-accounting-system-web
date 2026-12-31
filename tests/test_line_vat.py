"""Kaleme göre KDV: toplamlar, döküm, doğrulama ve eski veritabanlarının geçişi (#60)."""

import contextlib
from contextlib import closing
import csv
import io
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database import init_db
from database.init_db import migrate_schema
from hesap import invoices
import server
from tests.helpers import sign_in

SCHEMA = (ROOT_DIR / "database" / "schema.sql").read_text(encoding="utf-8")
RATES = (0, 1, 10, 20)
MAX_SUBTOTAL = 9_999_999_999_999
AMOUNTS = ("subtotal_cents", "vat_cents", "total_cents")


def line(cents, vat_rate, quantity=1, description="Hizmet"):
    return {"description": description, "quantity_milli": quantity * 1000, "unit_amount_cents": cents, "vat_rate": vat_rate}


def expected_breakdown(items):
    """Onaylanan kural, uygulamadan bağımsız: önce orana göre topla, sonra bir kez yarım yukarı yuvarla."""
    groups = {}
    for item in items:
        groups[item["vat_rate"]] = groups.get(item["vat_rate"], 0) + item["quantity_milli"] // 1000 * item["unit_amount_cents"]
    result = []
    for rate, subtotal in sorted(groups.items()):
        vat, rest = divmod(subtotal * rate, 100)
        result.append({"vat_rate": rate, "subtotal_cents": subtotal, "vat_cents": vat + (rest >= 50)})
    return result


class LineVatCase(unittest.TestCase):
    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(os.remove, path)
        self.path = server.DB_PATH = Path(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(SCHEMA)
            connection.execute("INSERT INTO businesses (id, name) VALUES (1, 'Test')")
            connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('test', 'x', 1)")
            server.starter_categories(connection, 1)
            connection.execute("INSERT INTO customers (id, business_id, name) VALUES (1, 1, 'Müşteri')")
            connection.commit()
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()
        sign_in(self.client, 1)

    def rows(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as connection:
            return connection.execute(sql, params).fetchall()

    def body(self, items, **extra):
        return {"customer_id": 1, "issue_date": "2026-01-01", "due_date": "2026-01-31",
                "items": items, **extra}

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:300])
        return response.get_json()

    def error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:300])
        self.assertEqual(list(response.get_json()), ["error"])
        return response.get_json()["error"]

    def create(self, *items, **extra):
        return self.ok(self.client.post("/api/invoices", json={**self.body(list(items)), **extra}), 201)

    def pay(self, invoice_id, cents, status=201):
        response = self.client.post(
            f"/api/invoices/{invoice_id}/payments", json={"amount_cents": cents, "payment_date": "2026-01-02"})
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def assert_amounts(self, invoice, subtotal, vat):
        self.assertEqual([invoice[key] for key in AMOUNTS], [subtotal, vat, subtotal + vat])


class AmountTests(LineVatCase):
    def test_ten_and_twenty_percent_on_the_same_invoice(self):
        invoice = self.create(line(10000, 20, 2), line(5000, 10), line(3000, 20))
        self.assert_amounts(invoice, 28000, 5100)
        self.assertEqual(invoice["vat_breakdown"], [
            {"vat_rate": 10, "subtotal_cents": 5000, "vat_cents": 500},
            {"vat_rate": 20, "subtotal_cents": 23000, "vat_cents": 4600},
        ])
        self.assertEqual([(item["vat_rate"], item["total_cents"]) for item in invoice["items"]],
                         [(20, 20000), (10, 5000), (20, 3000)])
        self.assertNotIn("vat_rate", invoice)
        self.assertEqual(self.ok(self.client.get(f"/api/invoices/{invoice['id']}")), invoice)

    def test_every_rate(self):
        for rate, vat in ((0, 0), (1, 100), (10, 1000), (20, 2000)):
            with self.subTest(rate):
                invoice = self.create(line(10000, rate))
                self.assert_amounts(invoice, 10000, vat)
                self.assertEqual(invoice["vat_breakdown"],
                                 [{"vat_rate": rate, "subtotal_cents": 10000, "vat_cents": vat}])
        invoice = self.create(*(line(10000, rate) for rate in reversed(RATES)))
        self.assert_amounts(invoice, 40000, 3100)
        self.assertEqual([group["vat_rate"] for group in invoice["vat_breakdown"]], list(RATES))

    def test_vat_is_rounded_per_rate_and_not_per_line(self):
        # Kalem kalem: 3 × yuvarla(0,4) = 0; grupta: yuvarla(1,2) = 1
        self.assert_amounts(self.create(*[line(2, 20)] * 3), 6, 1)
        # Kalem kalem: 2 × yuvarla(0,5) = 2; grupta: yuvarla(1,0) = 1
        self.assert_amounts(self.create(*[line(5, 10)] * 2), 10, 1)
        # Gruplar ayrı yuvarlanır: 0,5 → 1 ve 0,6 → 1; bütün KDV birlikte yuvarlansaydı 1 olurdu
        invoice = self.create(line(5, 10), line(3, 20))
        self.assert_amounts(invoice, 8, 2)
        self.assertEqual([group["vat_cents"] for group in invoice["vat_breakdown"]], [1, 1])

    def test_half_kurus_rounds_up(self):
        for number, (cents, rate, vat) in enumerate((
                (1050, 1, 11), (1049, 1, 10), (50, 1, 1), (49, 1, 0), (5, 10, 1), (4, 10, 0), (15, 10, 2), (2, 20, 0),
                (3, 20, 1))):
            with self.subTest(cents=cents, rate=rate):
                self.assert_amounts(self.create(line(cents, rate)), cents, vat)

    def test_largest_amounts(self):
        # 9.999.999.999.999 = 99.999 × 99.999.999 + 100.099.998; tek kalemde tam sayı olarak bölünmez
        big, rest = line(99_999_999, 20, 99_999), line(100_099_998, 20)
        self.assertEqual(big["quantity_milli"] // 1000 * big["unit_amount_cents"] + rest["unit_amount_cents"], MAX_SUBTOTAL)
        self.assert_amounts(self.create(big, rest), MAX_SUBTOTAL, 2_000_000_000_000)
        invoice = self.create(big, {**rest, "vat_rate": 10})
        self.assertEqual(invoice["vat_breakdown"], expected_breakdown([big, {**rest, "vat_rate": 10}]))
        self.assertEqual(self.pay(invoice["id"], invoice["total_cents"])["invoice_status"], "paid")
        # Sınır oranların her biri için değil bütün fatura içindir.
        self.assertIn("üst sınırı", self.error(self.client.post(
            "/api/invoices", json=self.body([big, rest, line(1, 0)]))))

    def test_update_replaces_the_rates(self):
        invoice = self.create(line(10000, 20), line(10000, 10))
        updated = self.ok(self.client.put(
            f"/api/invoices/{invoice['id']}", json=self.body([line(10000, 1), line(10000, 0)])))
        self.assert_amounts(updated, 20000, 100)
        self.assertEqual([group["vat_rate"] for group in updated["vat_breakdown"]], [0, 1])
        self.assertEqual(self.ok(self.client.get(f"/api/invoices/{invoice['id']}")), updated)

    def test_payments_and_status_follow_the_mixed_total(self):
        invoice = self.create(line(10000, 20), line(10000, 10))  # 20.000 + 2.000 + 1.000
        self.pay(invoice["id"], 23001, status=400)
        self.assertEqual(self.pay(invoice["id"], 20000)["invoice_status"], "partially_paid")
        self.pay(invoice["id"], 3001, status=400)
        last = self.pay(invoice["id"], 3000)
        self.assertEqual(last["invoice_status"], "paid")
        detail = self.ok(self.client.get(f"/api/invoices/{invoice['id']}"))
        self.assertEqual((detail["status"], detail["paid_cents"], detail["remaining_cents"]), ("paid", 23000, 0))
        undone = self.ok(self.client.delete(f"/api/invoices/{invoice['id']}/payments/{last['payment_id']}"))
        self.assertEqual(undone["invoice_status"], "partially_paid")

    def test_list_detail_csv_summary_and_pdf_agree(self):
        generator = random.Random(60)
        pending = 0
        for number in range(40):
            items = [line(generator.choice((1, 5, 49, 50, 333, 1050, 99_999)), generator.choice(RATES),
                          generator.randint(1, 3)) for _ in range(generator.randint(1, 6))]
            invoice = self.create(*items)
            breakdown = expected_breakdown(items)
            self.assertEqual(invoice["vat_breakdown"], breakdown)
            self.assert_amounts(invoice, *(sum(group[key] for group in breakdown) for key in AMOUNTS[:2]))
            pending += invoice["total_cents"]
        listed = self.ok(self.client.get("/api/invoices"))
        self.assertEqual(self.ok(self.client.get("/api/invoices?limit=100"))["items"], listed)
        exported = list(csv.DictReader(io.StringIO(
            self.client.get("/api/reports/invoices/export").get_data(as_text=True).lstrip("\ufeff")), delimiter=";"))
        self.assertEqual(len(listed), 40)
        for summary, row in zip(listed, exported, strict=True):
            self.assertNotIn("vat_rate", summary)
            self.assertNotIn("vat_breakdown", summary)
            detail = self.ok(self.client.get(f"/api/invoices/{summary['id']}"))
            self.assertEqual({key: detail[key] for key in summary}, summary)
            amount = f"{summary['total_cents'] // 100},{summary['total_cents'] % 100:02d}"
            self.assertEqual((row["Fatura No"], row["Toplam Tutar (TL)"], row["Kalan Bakiye (TL)"]),
                             (summary["invoice_number"], amount, amount))
            with mock.patch("hesap.reports.generate_invoice_pdf", return_value=b"%PDF-") as draw:
                self.client.get(f"/api/reports/invoices/{summary['id']}/pdf")
            draw.assert_called_once_with(detail)
        cards = self.ok(self.client.get("/api/dashboard/summary"))["cards"]
        self.assertEqual(cards["pending_receivables_cents"], pending)

    def test_detail_is_read_from_one_snapshot(self):
        """Okuma sırasında fatura değişirse toplam eski, döküm yeni kalemlerden gelmemeli."""
        invoice = self.create(line(10000, 20))
        seen = []

        def load_parties(connection, invoice_id):
            seen.append(connection.in_transaction)
            return original(connection, invoice_id)

        original = invoices.load_parties
        with mock.patch.object(invoices, "load_parties", load_parties):
            self.ok(self.client.get(f"/api/invoices/{invoice['id']}"))
            self.client.get(f"/api/reports/invoices/{invoice['id']}/pdf")
        self.assertEqual(seen, [True, True])


class ValidationTests(LineVatCase):
    def test_every_line_needs_a_valid_rate(self):
        invoice = self.create(line(10000, 20))
        missing = {key: value for key, value in line(100, 0).items() if key != "vat_rate"}
        bad_lines = [missing] + [line(100, rate) for rate in (18, -1, 5, 100, 2**63, "20", "", 20.0, True, False, None, [20])]
        for bad in bad_lines:
            for method, url in (("POST", "/api/invoices"), ("PUT", f"/api/invoices/{invoice['id']}")):
                with self.subTest(method=method, vat_rate=bad.get("vat_rate", "yok")):
                    message = self.error(self.client.open(url, method=method, json=self.body([line(100, 10), bad])))
                    self.assertEqual(message, "2. kalemin KDV oranı %0, %1, %10 veya %20 olmalıdır.")
        self.assertEqual(self.rows("SELECT invoice_number FROM invoices"), [("FTR-2026-001",)])
        self.assertEqual(self.ok(self.client.get(f"/api/invoices/{invoice['id']}")), invoice)

    def test_invoice_level_rate_is_rejected(self):
        """Önbellekteki eski arayüz oranı faturada gönderir; yok sayılsaydı fatura KDV'siz kaydedilirdi."""
        invoice = self.create(line(10000, 20))
        old_line = {key: value for key, value in line(100, 0).items() if key != "vat_rate"}
        for rate in (20, 0, None, "x"):
            for item in (old_line, line(100, 20)):
                for method, url in (("POST", "/api/invoices"), ("PUT", f"/api/invoices/{invoice['id']}")):
                    with self.subTest(method=method, vat_rate=rate, item=item):
                        message = self.error(self.client.open(
                            url, method=method, json=self.body([item], vat_rate=rate)))
                        self.assertIn("her kalem için ayrı", message)
                        self.assertIn("Sayfayı yenileyip", message)
        self.assertEqual(self.ok(self.client.get("/api/invoices"))[0]["total_cents"], 12000)
        self.assertEqual(len(self.rows("SELECT * FROM invoices")), 1)

    def test_database_rejects_other_rates(self):
        self.create(line(10000, 20))
        with self.assertRaises(sqlite3.IntegrityError):
            self.rows("UPDATE invoice_items SET vat_rate = 18")


def old_schema(version):
    """``schema.sql`` as it was in an earlier version (see ``migrate_schema``)."""
    def without(schema, pattern, replacement=""):
        shorter = re.sub(pattern, replacement, schema, flags=re.MULTILINE)
        if shorter == schema:
            raise AssertionError(f"şemada bulunamadı: {pattern}")
        return shorter

    rate_line = "    vat_rate INTEGER NOT NULL DEFAULT 0 CHECK (vat_rate IN (0, 1, 10, 20)),\n"
    schema = without(SCHEMA, " AUTOINCREMENT,", ",")
    if version == 12:
        return schema
    schema = without(schema, r"^    (currency TEXT .*'USD'.*|foreign_cents .*|exchange_rate_e4 .*)\n")
    if version == 11:
        return schema
    schema = without(schema, r"^    (created|updated)_by .*\n")
    schema = without(schema, r"^CREATE TABLE IF NOT EXISTS business_(members|invites) \((.*\n)+?\);\n")
    schema = without(schema, r"^CREATE INDEX IF NOT EXISTS idx_business_members_user .*\n")
    schema = without(schema, r"^    business_id INTEGER REFERENCES businesses\(id\) ON DELETE SET NULL,.*\n",
                     "    business_id INTEGER NOT NULL UNIQUE REFERENCES businesses(id) ON DELETE CASCADE,\n")
    if version < 10:
        schema = without(schema, r"^ +cancelled_at .*\n")
        schema = without(schema, r"^CREATE TABLE IF NOT EXISTS invoice_refunds \((.*\n)+?\);\n")
        schema = without(schema, r"^CREATE INDEX IF NOT EXISTS idx_invoice_refunds_invoice\n.*\n")
    if version < 9:
        schema = without(schema, r"^ +invoice_prefix .*\n")
        schema = without(schema, r"^CREATE TABLE IF NOT EXISTS invoice_counters \((.*\n)+?\);\n")
    if version < 8:
        schema = without(schema, r"^ +quantity_milli .*\n", "    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),\n")
        schema = without(schema, r"^ +unit TEXT .*\n")
    if version < 7:
        schema = without(schema, r",( --.*)?\n +vat_rate .*\n", "\n")  # son sütun: önceki satırın virgülü de gider
    if 2 <= version < 7:
        status = "        CHECK (status IN ('unpaid', 'partially_paid', 'paid', 'cancelled')),\n"
        assert status in schema
        schema = schema.replace(status, status + rate_line)
    if version < 6:
        schema = without(schema, r"^    (address|tax_office|tax_number) .*\n")
        schema = without(schema, r"^CREATE TABLE IF NOT EXISTS invoice_parties \((.*\n)+?\);\n")
    if version < 5:
        schema = without(schema, r"^CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice\n.*\n")
    if version < 4:
        schema = without(schema, r"^ +recovery_code_hash .*\n")
    if version < 3:
        schema = without(schema, r"^ +session_key .*\n")
    return schema


class FailingConnection(sqlite3.Connection):
    """Raises before statement number ``fail_at``, as if the program was stopped there."""

    fail_at, count = None, 0

    def execute(self, *args):
        if self.count == self.fail_at:
            raise KeyboardInterrupt
        self.count += 1
        return super().execute(*args)


class MigrationTests(unittest.TestCase):
    VERSIONS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        server.app.config["TESTING"] = True

    def make_database(self, version, invoices=150, name="eski.db", with_user=True):
        """An old database with random invoices; returns its path and the amounts by invoice id."""
        generator = random.Random(version)
        path = self.folder / f"{version}-{name}"
        expected = {}
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(old_schema(version))
            connection.execute("INSERT INTO businesses (id, name) VALUES (1, 'Eski')")
            if with_user:
                connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('eski', 'x', 1)")
            connection.execute("INSERT INTO customers (id, business_id, name) VALUES (1, 1, 'Müşteri')")
            for number in range(1, invoices + 1):
                rate = generator.choice(RATES)
                items = [(f"Kalem {i}", generator.randint(1, 5),
                          generator.choice((1, 5, 49, 50, 1050, generator.randint(1, 10**7), 1_000_000_000_000)))
                         for i in range(generator.choice((0, 1, 1, 2, 3, 6)))]
                subtotal = sum(quantity * cents for _, quantity, cents in items)
                vat = (subtotal * rate + 50) // 100
                if version == 1 and not vat:  # KDV satırı yazılmadığı için oranın izi yoktur
                    rate = 0
                columns = {"id": number, "business_id": 1, "customer_id": 1, "invoice_number": f"FTR-{number}",
                           "issue_date": "2026-01-01", "due_date": "2026-01-31"}
                if 2 <= version < 7:
                    columns["vat_rate"] = rate
                elif version == 1 and vat:  # v1: KDV ayrı bir kalemdi
                    items.append((f"KDV (%{rate})", 1, vat))
                if version >= 2 and number % 10 == 0:
                    # Kullanıcının yazdığı ve tutarı tutan satır: eski adım yeniden çalışırsa silinirdi.
                    items.append(("KDV (%20)", 1, (subtotal * 20 + 50) // 100 or 7))
                    subtotal += items[-1][2]
                    vat = (subtotal * rate + 50) // 100
                total = subtotal + vat
                paid = generator.choice((0, total // 2, total)) if total > 1 else 0
                columns["status"] = ("cancelled" if number % 7 == 0 and not paid else "unpaid" if not paid
                                     else "paid" if paid == total else "partially_paid")
                connection.execute(f"INSERT INTO invoices ({', '.join(columns)}) "
                                   f"VALUES ({', '.join('?' * len(columns))})", tuple(columns.values()))
                quantity_sql = "quantity_milli" if version >= 8 else "quantity"
                connection.executemany(f"INSERT INTO invoice_items (invoice_id, description, {quantity_sql}, unit_amount_cents) "
                                       f"VALUES (?, ?, ? * {1000 if version >= 8 else 1}, ?)", [(number, *item) for item in items])
                if version >= 7:
                    connection.execute("UPDATE invoice_items SET vat_rate = ? WHERE invoice_id = ?", (rate, number))
                if paid:
                    connection.execute("INSERT INTO invoice_payments (business_id, invoice_id, amount_cents, payment_date) "
                                       "VALUES (1, ?, ?, '2026-01-02')", (number, paid))
                expected[number] = {
                    "subtotal_cents": subtotal, "vat_cents": vat, "total_cents": total, "paid_cents": paid,
                    "remaining_cents": total - paid, "status": columns["status"]}
                expected[number]["items"] = [
                    (description, quantity, "adet", cents, rate) for description, quantity, cents in items
                    if version >= 2 or not description.startswith("KDV")]
            connection.commit()
        return path, expected

    @staticmethod
    def dump(path):
        with closing(sqlite3.connect(path)) as connection:
            return list(connection.iterdump())

    def columns(self, path, table):
        with closing(sqlite3.connect(path)) as connection:
            return sorted(row[1:] for row in connection.execute(f"PRAGMA table_info({table})"))

    def test_amounts_and_statuses_stay_the_same_from_every_version(self):
        for version in self.VERSIONS:
            with self.subTest(version=version):
                path, expected = self.make_database(version)
                server.DB_PATH = path
                server.ensure_database_schema()
                client = server.app.test_client()
                sign_in(client, 1)
                listed = {row["id"]: row for row in client.get("/api/invoices").get_json()}
                self.assertEqual(listed.keys(), expected.keys())
                for invoice_id, amounts in expected.items():
                    detail = client.get(f"/api/invoices/{invoice_id}").get_json()
                    items = [(item["description"], item["quantity_milli"] / 1000, item["unit"], item["unit_amount_cents"],
                              item["vat_rate"]) for item in detail["items"]]
                    self.assertEqual({key: listed[invoice_id][key] for key in amounts if key != "items"},
                                     {key: value for key, value in amounts.items() if key != "items"}, invoice_id)
                    self.assertEqual(items, amounts["items"])
                    self.assertEqual(sum(group["vat_cents"] for group in detail["vat_breakdown"]), detail["vat_cents"])
                    self.assertLessEqual(len(detail["vat_breakdown"]), 1)
                migrated = self.dump(path)
                server.ensure_database_schema()
                self.assertEqual(self.dump(path), migrated, "ikinci açılış bir şey değiştirmemeli")

    def test_result_has_the_columns_of_a_new_database(self):
        new = self.folder / "yeni.db"
        with closing(sqlite3.connect(new)) as connection:
            connection.executescript(SCHEMA)
        for version in self.VERSIONS:
            path, _ = self.make_database(version, invoices=3)
            server.DB_PATH = path
            server.ensure_database_schema()
            with closing(sqlite3.connect(path)) as connection:
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("INSERT INTO invoice_items (invoice_id, description, unit_amount_cents, vat_rate) "
                                       "VALUES (1, 'X', 1, 18)")
            for table in ("businesses", "invoices", "invoice_items", "invoice_counters", "invoice_refunds", "users",
                          "business_members", "business_invites", "transactions", "customers", "invoice_payments"):
                with self.subTest(version=version, table=table):
                    self.assertEqual(self.columns(path, table), self.columns(new, table))
        self.assertNotIn("vat_rate", [column[0] for column in self.columns(new, "invoices")])

    def test_init_script_gives_the_same_records(self):
        """``init_db.py`` ve demo scripti eski dosyada önce ``schema.sql`` dosyasını çalıştırır."""
        query = "SELECT invoice_id, description, quantity_milli, unit, unit_amount_cents, vat_rate FROM invoice_items ORDER BY id"
        for version in self.VERSIONS:
            with self.subTest(version=version):
                items = []
                for name, upgrade in (("sunucu.db", server.ensure_database_schema), ("script.db", init_db.initialize)):
                    path, _ = self.make_database(version, invoices=30, name=name)
                    with mock.patch.object(server, "DB_PATH", path), mock.patch.object(init_db, "DB_PATH", path), \
                            contextlib.redirect_stdout(io.StringIO()):
                        upgrade()
                    with closing(sqlite3.connect(path)) as connection:
                        items.append(connection.execute(query).fetchall())
                self.assertEqual(*items)

    def test_interrupted_migration_changes_nothing_and_can_be_repeated(self):
        for version in (1, 2, 6, 7, 8, 9, 10, 11, 12):
            # Oturum anahtarları rastgeledir; kullanıcısız veritabanı her seferinde aynı sonucu verir.
            path, _ = self.make_database(version, invoices=12, with_user=False)
            before = self.dump(path)
            with closing(sqlite3.connect(path, factory=FailingConnection)) as connection:
                migrate_schema(connection)
                steps = connection.count
                migrated = list(connection.iterdump())
            self.assertEqual(self.dump(path), before, "commit çağıranın işidir")
            self.assertGreater(steps, 5)
            for fail_at in range(steps):
                with self.subTest(version=version, fail_at=fail_at):
                    with closing(sqlite3.connect(path, factory=FailingConnection)) as connection:
                        connection.fail_at = fail_at
                        with self.assertRaises(KeyboardInterrupt):
                            migrate_schema(connection)
                        connection.commit()  # yarım kalan işlem geri alınmış olmalı
                    self.assertEqual(self.dump(path), before)
            server.DB_PATH = path
            server.ensure_database_schema()
            self.assertEqual(self.dump(path), migrated)

    def test_current_database_with_a_lookalike_vat_line_is_left_alone(self):
        """v2 adımı ``invoices.vat_rate`` sütununun yokluğuna bakıyordu; o sütun artık hiç yok."""
        path = self.folder / "yeni.db"
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(SCHEMA)
            connection.execute("INSERT INTO businesses (id, name) VALUES (1, 'Yeni')")
            connection.execute("INSERT INTO customers (id, business_id, name) VALUES (1, 1, 'Müşteri')")
            connection.execute("INSERT INTO invoices (id, business_id, customer_id, invoice_number, issue_date, due_date) "
                               "VALUES (1, 1, 1, 'FTR-1', '2026-01-01', '2026-01-31')")
            connection.executemany(
                "INSERT INTO invoice_items (invoice_id, description, unit_amount_cents, vat_rate) VALUES (1, ?, ?, ?)",
                [("Hizmet", 10000, 10), ("KDV (%20)", 2000, 0)])
            connection.commit()
        before = self.dump(path)
        server.DB_PATH = path
        for _ in range(2):
            server.ensure_database_schema()
            self.assertEqual(self.dump(path), before)

    def test_invoices_written_by_an_older_program_keep_their_rate(self):
        """Yeni veritabanını eski sürüm açarsa sütunu 0 değeriyle geri ekler; oranını yalnızca kendi faturasına yazar."""
        path, _ = self.make_database(6, invoices=0)
        server.DB_PATH = path
        server.ensure_database_schema()
        with closing(sqlite3.connect(path)) as connection:
            insert_invoice = ("INSERT INTO invoices (id, business_id, customer_id, invoice_number, issue_date, due_date{}) "
                              "VALUES (?, 1, 1, ?, '2026-01-01', '2026-01-31'{})")
            connection.execute(insert_invoice.format("", ""), (1, "YENI"))
            connection.executemany(
                "INSERT INTO invoice_items (invoice_id, description, unit_amount_cents, vat_rate) VALUES (1, 'X', 100, ?)",
                [(10,), (20,)])
            connection.execute("ALTER TABLE invoices ADD COLUMN vat_rate INTEGER NOT NULL DEFAULT 0 "
                               "CHECK (vat_rate IN (0, 1, 10, 20))")
            connection.execute(insert_invoice.format(", vat_rate", ", 20"), (2, "ESKI"))
            connection.execute("INSERT INTO invoice_items (invoice_id, description, unit_amount_cents) VALUES (2, 'X', 100)")
            connection.commit()
        server.ensure_database_schema()
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute("SELECT invoice_id, vat_rate FROM invoice_items ORDER BY id").fetchall(),
                             [(1, 10), (1, 20), (2, 20)])
        self.assertNotIn("vat_rate", [column[0] for column in self.columns(path, "invoices")])


if __name__ == "__main__":
    unittest.main()
