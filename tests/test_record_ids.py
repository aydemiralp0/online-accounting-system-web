"""Silinen kaydın numarası (``id``) başka bir kayda verilmez (#98)."""

from contextlib import closing
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest

import server
from database import backup, init_db
from database.init_db import AUTOINCREMENT_TABLES, migrate_schema
from database.seed_demo import ensure_schema, seed_demo_data
from tests.helpers import sign_in
from tests.test_line_vat import FailingConnection, old_schema


def rows(path, sql, *args):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql, args).fetchall()


class TemporaryFolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


class DeletedIdTests(TemporaryFolderCase):
    def setUp(self):
        super().setUp()
        server.DB_PATH = self.folder / "hesap.db"
        init_db.initialize(server.DB_PATH)
        with closing(sqlite3.connect(server.DB_PATH)) as connection:
            connection.execute("INSERT INTO businesses (id, name) VALUES (1, 'Test')")
            connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('test', 'x', 1)")
            init_db.starter_categories(connection, 1)
            connection.commit()
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()
        sign_in(self.client, 1)
        self.customer_id = self.post("/api/customers", name="Müşteri")["id"]

    def post(self, url, **body):
        response = self.client.post(url, json=body)
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()

    def delete(self, url, found=True):
        self.assertIn(self.client.delete(url).status_code, (200, 204) if found else (404,), url)

    def invoice_body(self, cents=10000):
        return {"customer_id": self.customer_id, "issue_date": "2026-01-01", "due_date": "2026-01-31",
                "items": [{"description": "Hizmet", "quantity_milli": 1000, "unit": "adet",
                           "unit_amount_cents": cents, "vat_rate": 0}]}

    def check_not_reused(self, url, create, change=None):
        """Delete the newest record, add another one, then repeat the requests of a stale tab."""
        old = create()
        self.delete(f"{url}/{old}")
        new = create()
        self.assertGreater(new, old)
        if change is not None:
            self.assertEqual(self.client.put(f"{url}/{old}", json=change).status_code, 404)
        self.delete(f"{url}/{old}", found=False)
        self.delete(f"{url}/{new}")

    def test_transaction(self):
        body = {"type": "income", "cents": 100, "date": "2026-01-01",
                "category": "Ürün satışı", "description": "Satış"}
        self.check_not_reused("/api/transactions", lambda: self.post("/api/transactions", **body)["id"], body)

    def test_customer(self):
        self.check_not_reused("/api/customers", lambda: self.post("/api/customers", name="Yeni")["id"], {"name": "Eski"})

    def test_category(self):
        body = {"name": "Yeni", "type": "income"}
        self.check_not_reused("/api/categories", lambda: self.post("/api/categories", **body)["id"], {"name": "Eski"})

    def test_invite(self):
        self.check_not_reused("/api/invites", lambda: self.post("/api/invites", role="viewer")["id"])

    def test_invoice(self):
        self.check_not_reused("/api/invoices", lambda: self.post("/api/invoices", **self.invoice_body())["id"],
                              self.invoice_body(500))

    def test_payment_of_a_stale_tab_does_not_reach_the_next_invoice(self):
        old = self.post("/api/invoices", **self.invoice_body())["id"]
        self.delete(f"/api/invoices/{old}")
        new = self.post("/api/invoices", **self.invoice_body())["id"]
        response = self.client.post(f"/api/invoices/{old}/payments", json={"amount_cents": 1000, "payment_date": "2026-01-02"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(f"/api/invoices/{new}").get_json()["paid_cents"], 0)

    def test_payment_and_refund(self):
        invoice = f"/api/invoices/{self.post('/api/invoices', **self.invoice_body(100000))['id']}"

        def pay():
            return self.post(f"{invoice}/payments", amount_cents=70000, payment_date="2026-01-02")["payment_id"]

        self.check_not_reused(f"{invoice}/payments", pay)
        pay()
        self.assertEqual(self.client.post(f"{invoice}/cancel", json={"refund_cents": 70000}).status_code, 200)
        self.delete(f"{invoice}/refunds/{rows(server.DB_PATH, 'SELECT id FROM invoice_refunds')[0][0]}")
        self.check_not_reused(f"{invoice}/refunds", lambda: self.post(
            f"{invoice}/refunds", amount_cents=1000, refund_date="2026-01-03")["refund_id"])


def parts(sql):
    """The column and constraint definitions of a CREATE statement, in any order."""
    sql = re.sub(r"--.*", "", sql)
    head, body = sql.split("(", 1)
    found, depth = [""], 0
    for char in body.rstrip()[:-1]:
        depth += (char == "(") - (char == ")")
        if char == "," and not depth:
            found.append("")
        else:
            found[-1] += char
    return " ".join(head.replace('"', "").split()), sorted("".join(part.split()) for part in found)


def described(path):
    """Every table and index with its complete definition."""
    return {name: parts(sql) for name, sql in rows(path, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")}


class MigrationTests(TemporaryFolderCase):
    def make_old(self, version=12, name="eski.db"):
        """The demo records, with authors, categories, invites and refunds, in an older schema."""
        full, path = self.folder / f"tam-{name}", self.folder / name
        seed_demo_data(full)
        with closing(sqlite3.connect(full)) as connection:
            connection.executescript("""
                UPDATE transactions SET created_by = 1, updated_by = 1;
                INSERT INTO business_invites (business_id, code_hash, role, created_by, expires_at)
                VALUES (1, 'a', 'viewer', 1, '2099-01-01'), (1, 'b', 'editor', 1, '2099-01-01');
                INSERT INTO invoice_refunds (business_id, invoice_id, amount_cents, refund_date)
                SELECT 1, id, 5, '2026-01-01' FROM invoices LIMIT 3;
                DELETE FROM customers WHERE id = (SELECT MIN(id) FROM customers c
                    WHERE NOT EXISTS (SELECT 1 FROM invoices WHERE customer_id = c.id));
            """)
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(old_schema(version))
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("ATTACH ? AS tam", (str(full),))
            for (table,) in connection.execute(
                    "SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'").fetchall():
                names = ", ".join(row[1] for row in connection.execute(f"PRAGMA main.table_info({table})"))
                connection.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM tam.{table}")
            connection.commit()
        self.assertEqual(rows(path, "PRAGMA foreign_key_check"), [])
        return path

    @staticmethod
    def records(path):
        with closing(sqlite3.connect(path)) as connection:
            connection.row_factory = sqlite3.Row
            tables = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name <> 'sqlite_sequence'")]
            return {table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in tables}

    def upgrades(self):
        """Every way that opens an old file."""
        def restore(path):
            source = path.rename(path.with_suffix(".yedek"))
            backup.restore_database(source, path)

        def seed(path):
            with closing(sqlite3.connect(path)) as connection:
                ensure_schema(connection)

        def start(path):
            server.DB_PATH = path
            server.ensure_database_schema()

        return {"sunucu": start, "init_db": init_db.initialize, "yedek": restore, "demo": seed}

    def test_every_record_and_rule_is_kept(self):
        new = self.folder / "yeni.db"
        init_db.initialize(new)
        for name, upgrade in self.upgrades().items():
            with self.subTest(name):
                path = self.make_old(name=f"{name}.db")
                before = self.records(path)
                self.assertTrue(all(before.values()), {table for table in before if not before[table]})
                upgrade(path)
                self.assertEqual(self.records(path), before)
                self.assertEqual(rows(path, "PRAGMA foreign_key_check"), [])
                self.assertEqual(rows(path, "PRAGMA integrity_check"), [("ok",)])
                self.assertEqual(described(path), described(new))
                self.assertEqual(dict(rows(path, "SELECT name, seq FROM sqlite_sequence")),
                                 {table: max(row["id"] for row in before[table]) for table in AUTOINCREMENT_TABLES})
                content = path.read_bytes()
                server.DB_PATH = path
                server.ensure_database_schema()
                self.assertEqual(path.read_bytes(), content, "ikinci açılış bir şey değiştirmemeli")

    def test_every_version_gets_the_schema_of_a_new_database(self):
        new = self.folder / "yeni.db"
        init_db.initialize(new)
        for version in range(1, 13):
            for name, upgrade in self.upgrades().items():
                with self.subTest(version=version, upgrade=name):
                    path = self.folder / f"{version}-{name}.db"
                    with closing(sqlite3.connect(path)) as connection:
                        connection.executescript(old_schema(version))
                    upgrade(path)
                    self.assertEqual(described(path), described(new))

    def test_deletes_behave_as_before(self):
        path = self.make_old()
        init_db.initialize(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with self.assertRaises(sqlite3.IntegrityError):  # tahsilatlı fatura
                connection.execute("DELETE FROM invoices WHERE id = (SELECT invoice_id FROM invoice_payments)")
            with self.assertRaises(sqlite3.IntegrityError):  # kullanılan kategori
                connection.execute("DELETE FROM categories WHERE id = (SELECT category_id FROM transactions)")
            connection.execute("DELETE FROM invoice_payments")
            connection.execute("DELETE FROM invoice_refunds")
            connection.execute("DELETE FROM invoices")
            for table in ("invoice_items", "invoice_parties"):
                self.assertEqual(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))
            connection.execute("DELETE FROM users")
            self.assertEqual(connection.execute("SELECT DISTINCT created_by, updated_by FROM transactions").fetchall(),
                             [(None, None)])

    def test_interrupted_migration_changes_nothing(self):
        path = self.make_old()
        before = path.read_bytes()
        with closing(sqlite3.connect(path, factory=FailingConnection)) as connection:
            migrate_schema(connection)
            steps = connection.count
        self.assertEqual(path.read_bytes(), before, "commit çağıranın işidir")
        for fail_at in range(steps):
            with self.subTest(fail_at=fail_at), closing(sqlite3.connect(path, factory=FailingConnection)) as connection:
                connection.fail_at = fail_at
                with self.assertRaises(KeyboardInterrupt):
                    migrate_schema(connection)
                connection.commit()
                self.assertEqual(path.read_bytes(), before)

    def test_open_transaction_with_foreign_keys_is_refused(self):
        """Yabancı anahtarlar işlem içinde kapatılamaz; tablo silinseydi bağlı kayıtlar da silinirdi."""
        path = self.make_old()
        before = self.records(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN")
            with self.assertRaises(RuntimeError):
                migrate_schema(connection)
            connection.commit()
        self.assertEqual(self.records(path), before)

    def test_existing_broken_reference_does_not_block_the_upgrade(self):
        path = self.make_old()
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("DELETE FROM customers WHERE id = (SELECT customer_id FROM invoices)")
            connection.commit()
        broken = rows(path, "PRAGMA foreign_key_check")
        before = self.records(path)
        self.assertTrue(broken)
        init_db.initialize(path)
        self.assertCountEqual(rows(path, "PRAGMA foreign_key_check"), broken)
        self.assertEqual(self.records(path), before)

    def test_foreign_keys_are_on_after_the_demo_script_upgrades(self):
        with closing(sqlite3.connect(self.make_old())) as connection:
            ensure_schema(connection)
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone(), (1,))

    def test_backup_keeps_the_last_used_ids(self):
        path = self.folder / "hesap.db"
        seed_demo_data(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("INSERT INTO customers (id, business_id, name) VALUES (500, 1, 'Silinen')")
            connection.execute("DELETE FROM customers WHERE id = 500")
            connection.commit()
        saved = backup.backup_database(path)
        path.unlink()
        backup.restore_database(saved, path)
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute(
                "INSERT INTO customers (business_id, name) VALUES (1, 'Yeni')").lastrowid, 501)

    def test_demo_reset_does_not_reuse_ids(self):
        path = self.folder / "hesap.db"
        seed_demo_data(path)
        last = dict(rows(path, "SELECT name, seq FROM sqlite_sequence"))
        seed_demo_data(path, reset=True)
        for table in ("transactions", "customers", "invoices", "invoice_payments"):
            self.assertGreater(rows(path, f"SELECT MIN(id) FROM {table}")[0][0], last[table])


if __name__ == "__main__":
    unittest.main()
