"""Bir işletmede birden çok kullanıcı: üyelik, davet, roller ve kaydı ekleyen/değiştiren (#66)."""

from contextlib import closing
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import server
from tests.test_line_vat import SCHEMA, line, old_schema

SALE = {"type": "income", "cents": 100, "date": "2026-01-01", "category": "Hizmet geliri", "description": "Satış"}
PASSWORD = "sifre_12345"


class MemberCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = server.DB_PATH = Path(folder.name) / "hesap.db"
        with closing(sqlite3.connect(self.path)) as connection:
            connection.executescript(SCHEMA)
        server.app.config["TESTING"] = True
        server.clear_rate_limits()
        self.addCleanup(server.clear_rate_limits)
        # Yavaş PBKDF2 burada denenmiyor.
        for name in ("hesap.auth.hash_password", "hesap.auth.check_password"):
            fake = (lambda text: f"x{text}") if name.endswith("hash_password") else (lambda stored, text: stored == f"x{text}")
            patcher = mock.patch(name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.owner = self.register("sahip")

    def register(self, name, status=201, **extra):
        client = server.app.test_client()
        response = client.post("/api/auth/register", json={"username": name, "password": PASSWORD, **extra})
        server.clear_rate_limits()
        self.assertEqual(response.status_code, status, response.get_json())
        return client

    def login(self, name):
        client = server.app.test_client()
        self.ok(client.post("/api/auth/login", json={"username": name, "password": PASSWORD}))
        return client

    def ok(self, response, status=200):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:300])
        return response.get_json()

    def error(self, response, status=400):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:300])
        return response.get_json()["error"]

    def rows(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(sql, params).fetchall()
            connection.commit()
            return rows

    def invite(self, role, client=None):
        response = (client or self.owner).post("/api/invites", json={"role": role})
        return self.ok(response, 201)["code"]

    def join(self, name, role):
        """New user in the owner's business."""
        return self.register(name, invite_code=self.invite(role))

    def me(self, client):
        return self.ok(client.get("/api/auth/me"))

    def members(self, client=None):
        return {row["username"]: row for row in self.ok((client or self.owner).get("/api/members"))}

    def member_url(self, name):
        return f"/api/members/{self.members()[name]['user_id']}"


class RoleTests(MemberCase):
    def test_two_users_work_in_the_same_business(self):
        editor = self.join("duzenleyen", "editor")
        self.ok(editor.post("/api/transactions", json=SALE), 201)
        self.assertEqual([row["description"] for row in self.ok(self.owner.get("/api/transactions"))], ["Satış"])
        me = self.me(editor)
        self.assertEqual((me["business_name"], me["role"], me["is_shared"]), ("sahip işletmesi", "editor", True))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM businesses"), [(1,)])

    def test_viewer_reads_everything_and_changes_nothing(self):
        self.ok(self.owner.post("/api/transactions", json=SALE), 201)
        customer = self.ok(self.owner.post("/api/customers", json={"name": "M"}), 201)["id"]
        invoice = self.ok(self.owner.post("/api/invoices", json={
            "customer_id": customer, "issue_date": "2026-01-01", "due_date": "2026-01-31", "items": [line(100, 20)]}), 201)["id"]
        viewer = self.join("izleyen", "viewer")
        for url in ("/api/transactions", "/api/customers", "/api/invoices", f"/api/invoices/{invoice}", "/api/categories",
                    "/api/business", "/api/dashboard/summary", "/api/reports/summary", "/api/members",
                    "/api/reports/transactions/export", f"/api/reports/invoices/{invoice}/pdf"):
            with self.subTest(url):
                self.assertEqual(viewer.get(url).status_code, 200)
        before = self.dump()
        # Kural yolun kendisinden çıkarılır: yeni bir yazma ucu da burada kendiliğinden denenir.
        personal = {"/api/auth/login", "/api/auth/register", "/api/auth/recover", "/api/auth/logout", "/api/auth/password",
                    "/api/auth/recovery-code", "/api/businesses/join", "/api/businesses/switch", "/api/members/me"}
        tried = 0
        for rule in server.app.url_map.iter_rules():
            for method in rule.methods - {"GET", "HEAD", "OPTIONS"}:
                if rule.rule in personal:
                    continue
                with self.subTest(method=method, rule=rule.rule):
                    response = viewer.open(re.sub("<.*?>", "1", rule.rule), method=method, json={})
                    self.assertIn("yetki", self.error(response, 403))
                    tried += 1
        self.assertGreater(tried, 20)
        self.assertEqual(self.dump(), before)

    def dump(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return list(connection.iterdump())

    def test_only_admins_manage_the_business_and_its_members(self):
        editor = self.join("duzenleyen", "editor")
        before = self.dump()
        owner_id = self.members()["sahip"]["user_id"]
        for method, url, body in (("PUT", "/api/business", {"name": "X"}), ("POST", "/api/invites", {"role": "admin"}),
                                  ("GET", "/api/invites", None), ("DELETE", "/api/invites/1", None),
                                  ("PUT", f"/api/members/{owner_id}", {"role": "viewer"}), ("DELETE", f"/api/members/{owner_id}", None)):
            with self.subTest(method=method, url=url):
                self.assertIn("yönetici", self.error(editor.open(url, method=method, json=body), 403))
        self.assertEqual(self.dump(), before)

    def test_role_change_applies_to_the_open_session(self):
        editor = self.join("duzenleyen", "editor")
        self.ok(self.owner.put(self.member_url("duzenleyen"), json={"role": "viewer"}))
        self.error(editor.post("/api/transactions", json=SALE), 403)
        self.ok(self.owner.put(self.member_url("duzenleyen"), json={"role": "admin"}))
        self.ok(editor.put("/api/business", json={"name": "Ortak İşletme"}))
        self.assertEqual(self.me(self.owner)["business_name"], "Ortak İşletme")
        for role in ("owner", "", None, 5, []):
            self.error(self.owner.put(self.member_url("duzenleyen"), json={"role": role}))

    def test_last_admin_stays(self):
        self.join("duzenleyen", "editor")
        own = self.member_url("sahip")
        self.assertIn("son yönetici", self.error(self.owner.put(own, json={"role": "editor"}), 409))
        self.assertIn("son yönetici", self.error(self.owner.delete(own), 409))
        self.assertIn("son yönetici", self.error(self.owner.delete("/api/members/me"), 409))
        self.ok(self.owner.put(self.member_url("duzenleyen"), json={"role": "admin"}))
        self.ok(self.owner.delete("/api/members/me"))

    def test_two_admins_cannot_remove_each_other_at_once(self):
        second = self.join("ikinci", "admin")
        ids = [self.members()[name]["user_id"] for name in ("sahip", "ikinci")]
        statuses, gate = [], threading.Barrier(2)

        def remove(client, user_id):
            gate.wait()
            statuses.append(client.delete(f"/api/members/{user_id}").status_code)
        threads = [threading.Thread(target=remove, args=pair) for pair in ((self.owner, ids[1]), (second, ids[0]))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses.count(200), 1, statuses)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM business_members WHERE role = 'admin'"), [(1,)])


class InviteTests(MemberCase):
    def test_code_works_once(self):
        code = self.invite("viewer")
        self.assertRegex(code, r"^([0-9A-Z]{4}-){3}[0-9A-Z]{4}$")
        self.assertNotIn(code, "\n".join(map(str, self.rows("SELECT * FROM business_invites"))))
        self.register("ilk", invite_code=code.lower().replace("-", " "))
        self.register("ikinci", status=400, invite_code=code)
        self.assertEqual(self.rows("SELECT username FROM users ORDER BY id"), [("sahip",), ("ilk",)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM businesses"), [(1,)])

    def test_code_expires_after_seven_days(self):
        code = self.invite("viewer")
        (days,), = self.rows("SELECT julianday(expires_at) - julianday(created_at) FROM business_invites")
        self.assertAlmostEqual(days, 7, places=4)
        self.rows("UPDATE business_invites SET expires_at = datetime('now', '-1 second')")
        self.assertIn("süresi", self.error(self.register("gec", status=400, invite_code=code).post(
            "/api/auth/register", json={"username": "gec", "password": PASSWORD, "invite_code": code})))
        self.assertEqual(self.ok(self.owner.get("/api/invites")), [])

    def test_wrong_codes(self):
        for code in ("0000-0000-0000-0000", "x", 5, [], "\ud800"):
            self.register("yeni", status=400, invite_code=code)
        for empty in ("", "  ", None):  # alan boş bırakılırsa kendi işletmesi açılır
            self.register(f"yeni{len(str(empty))}", invite_code=empty)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM business_members WHERE business_id = 1"), [(1,)])

    def test_admin_lists_and_revokes_codes(self):
        code = self.invite("editor")
        (row,) = self.ok(self.owner.get("/api/invites"))
        self.assertEqual((row["role"], row["created_by"]), ("editor", "sahip"))
        self.assertNotIn(code, str(row))
        other = self.register("baska")
        self.error(other.delete(f"/api/invites/{row['id']}"), 404)
        self.ok(self.owner.delete(f"/api/invites/{row['id']}"))
        self.register("yeni", status=400, invite_code=code)
        for role in ("owner", None, 5):
            self.error(self.owner.post("/api/invites", json={"role": role}))

    def test_existing_user_joins_and_switches(self):
        guest = self.register("misafir")
        self.ok(guest.post("/api/transactions", json={**SALE, "description": "Misafirin"}), 201)
        joined = self.ok(guest.post("/api/businesses/join", json={"code": self.invite("viewer")}))
        self.assertEqual(joined["business_name"], "sahip işletmesi")
        me = self.me(guest)
        self.assertEqual((me["role"], [(row["name"], row["role"]) for row in me["businesses"]]),
                         ("viewer", [("misafir işletmesi", "admin"), ("sahip işletmesi", "viewer")]))
        self.error(guest.post("/api/transactions", json=SALE), 403)
        self.assertEqual(self.ok(guest.get("/api/transactions")), [])
        code = self.invite("admin")
        self.error(guest.post("/api/businesses/join", json={"code": code}), 409)  # zaten üye; kod harcanmaz
        self.assertEqual(len(self.ok(self.owner.get("/api/invites"))), 1)

        self.ok(guest.post("/api/businesses/switch", json={"business_id": me["businesses"][0]["id"]}))
        self.assertEqual([row["description"] for row in self.ok(guest.get("/api/transactions"))], ["Misafirin"])
        self.assertEqual(self.me(self.login("misafir"))["business_name"], "misafir işletmesi")
        for wrong in (99, None, "1", 2**63, True):
            self.assertIn(guest.post("/api/businesses/switch", json={"business_id": wrong}).status_code, (400, 404))
        self.error(self.owner.post("/api/businesses/switch", json={"business_id": me["businesses"][0]["id"]}), 404)


class LeavingTests(MemberCase):
    def test_removed_member_loses_access_and_can_still_sign_in(self):
        editor = self.join("duzenleyen", "editor")
        self.ok(self.owner.delete(self.member_url("duzenleyen")))
        self.error(editor.get("/api/transactions"), 401)
        again = self.login("duzenleyen")  # hiçbir işletmesi kalmadı: boş bir işletme açılır
        me = self.me(again)
        self.assertEqual((me["business_name"], me["role"]), ("duzenleyen işletmesi", "admin"))
        self.assertTrue(self.ok(again.get("/api/categories")))
        self.assertEqual(list(self.members()), ["sahip"])

    def test_leaving_opens_another_business(self):
        guest = self.register("misafir")
        self.ok(guest.post("/api/businesses/join", json={"code": self.invite("viewer")}))
        self.ok(guest.delete("/api/members/me"))
        self.assertEqual(self.me(guest)["business_name"], "misafir işletmesi")
        self.error(self.owner.delete("/api/members/999"), 404)
        self.error(self.owner.put(f"/api/members/{self.me_id('misafir')}", json={"role": "admin"}), 404)

    def assert_only_the_owners_code_works(self, former, codes, kept):
        """``former`` created ``codes`` (one per role) and is no longer an admin of the owner's business."""
        self.assertEqual({row["created_by"] for row in self.ok(self.owner.get("/api/invites"))}, {"sahip"})
        for number, code in enumerate(codes):
            self.assertIn("geçersiz", self.error(former.post("/api/businesses/join", json={"code": code})))
            self.register(f"arkadas{number}", status=400, invite_code=code)
        self.register("davetli", invite_code=kept)
        self.assertEqual(self.members()["davetli"]["role"], "viewer")

    def second_admin(self):
        """A second admin, their codes and a code of the owner."""
        second = self.join("ikinci", "admin")
        return second, [self.invite(role, second) for role in ("admin", "editor", "viewer")], self.invite("viewer")

    def test_codes_of_a_removed_admin_stop_working(self):
        second, codes, kept = self.second_admin()
        self.ok(self.owner.delete(self.member_url("ikinci")))
        self.assert_only_the_owners_code_works(self.login("ikinci"), codes, kept)

    def test_codes_of_an_admin_who_left_stop_working(self):
        for url in ("/api/members/me", None):  # kendi numarasıyla çıkarma da ayrılmadır
            with self.subTest(url):
                self.setUp()
                second, codes, kept = self.second_admin()
                self.ok(second.delete(url or self.member_url("ikinci")))
                self.assert_only_the_owners_code_works(second, codes, kept)

    def test_codes_of_a_demoted_admin_stop_working(self):
        for role in ("editor", "viewer"):
            with self.subTest(role):
                self.setUp()
                second, codes, kept = self.second_admin()
                self.ok(self.owner.put(self.member_url("ikinci"), json={"role": role}))
                self.ok(second.delete("/api/members/me"))
                self.assert_only_the_owners_code_works(second, codes, kept)

    def test_codes_do_not_come_back_with_the_admin_role(self):
        second, codes, _ = self.second_admin()
        for role in ("editor", "admin"):
            self.ok(self.owner.put(self.member_url("ikinci"), json={"role": role}))
        for code in codes:
            self.register("yeni", status=400, invite_code=code)

    def test_code_stored_after_its_admin_lost_the_role_is_rejected(self):
        """Davet, çıkarmayla aynı anda veya bu düzeltmeden önceki sürümde kaydedilmiş olabilir."""
        second, codes, kept = self.second_admin()
        self.rows("UPDATE business_members SET role = 'editor' WHERE user_id = ?", self.me_id("ikinci"))
        for code in codes:
            self.register("yeni", status=400, invite_code=code)
        self.register("davetli", invite_code=kept)

    def test_codes_for_other_businesses_and_refused_changes_are_kept(self):
        second = self.register("ikinci")
        own = self.invite("viewer", second)
        self.ok(second.post("/api/businesses/join", json={"code": self.invite("admin")}))
        kept = self.invite("viewer")
        self.ok(self.owner.put(self.member_url("sahip"), json={"role": "admin"}))
        self.ok(self.owner.delete(self.member_url("ikinci")))
        self.error(self.owner.put(self.member_url("sahip"), json={"role": "viewer"}), 409)
        self.error(self.owner.delete("/api/members/me"), 409)
        self.register("birinci", invite_code=own)
        self.register("davetli", invite_code=kept)

    def me_id(self, name):
        return self.rows("SELECT id FROM users WHERE username = ?", name)[0][0]

    def test_tab_of_another_business_is_rejected(self):
        """Çerez bütün sekmelerde ortaktır: eski sekme kaydı yanlış işletmeye yazmamalı."""
        guest = self.register("misafir")
        old_tab = {"X-Business-Id": str(self.me(guest)["business_id"])}
        self.ok(guest.get("/api/transactions", headers=old_tab))
        self.ok(guest.post("/api/businesses/join", json={"code": self.invite("admin")}))
        for method in ("GET", "POST"):
            self.assertIn("yenileyin", self.error(guest.open("/api/transactions", method=method, json=SALE, headers=old_tab), 409))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM transactions"), [(0,)])

    def test_password_change_works_after_another_device_switched(self):
        guest = self.register("misafir")
        phone = self.login("misafir")
        self.ok(phone.post("/api/businesses/join", json={"code": self.invite("viewer")}))
        body = {"current_password": PASSWORD, "new_password": "yeni_sifre_1"}
        self.ok(phone.post("/api/auth/recovery-code", json={"current_password": PASSWORD}))  # izleyici de kendi hesabını yönetir
        self.ok(guest.post("/api/auth/password", json=body))
        self.error(phone.get("/api/transactions"), 401)
        self.assertEqual(self.me(guest)["business_name"], "misafir işletmesi")


class AuthorTests(MemberCase):
    def setUp(self):
        super().setUp()
        self.editor = self.join("duzenleyen", "editor")

    def authors(self, record):
        return record["created_by"], record["updated_by"]

    def test_transactions_and_customers(self):
        record = self.ok(self.owner.post("/api/transactions", json=SALE), 201)
        self.assertEqual(self.authors(record), ("sahip", None))
        changed = self.ok(self.editor.put(f"/api/transactions/{record['id']}", json={**SALE, "cents": 5}))
        self.assertEqual(self.authors(changed), ("sahip", "duzenleyen"))
        self.assertEqual(self.authors(self.ok(self.owner.get("/api/transactions"))[0]), ("sahip", "duzenleyen"))

        customer = self.ok(self.editor.post("/api/customers", json={"name": "M"}), 201)
        self.ok(self.owner.put(f"/api/customers/{customer['id']}", json={"name": "N"}))
        for url in ("/api/customers", f"/api/customers/{customer['id']}"):
            found = self.ok(self.owner.get(url))
            self.assertEqual(self.authors(found[0] if isinstance(found, list) else found), ("duzenleyen", "sahip"))
        self.ok(self.editor.post("/api/imports/transactions", json={"records": [{**SALE, "description": "CSV"}]}), 201)
        self.assertEqual(self.authors(self.ok(self.owner.get("/api/transactions?q=CSV"))[0]), ("duzenleyen", None))

    def test_invoices_payments_and_refunds(self):
        customer = self.ok(self.owner.post("/api/customers", json={"name": "M"}), 201)["id"]
        body = {"customer_id": customer, "issue_date": "2026-01-01", "due_date": "2026-01-31", "items": [line(100, 0)]}
        invoice = self.ok(self.owner.post("/api/invoices", json=body), 201)
        url = f"/api/invoices/{invoice['id']}"
        self.assertEqual(self.authors(invoice), ("sahip", None))
        self.assertEqual(self.authors(self.ok(self.editor.put(url, json=body))), ("sahip", "duzenleyen"))
        self.ok(self.editor.post(f"{url}/payments", json={"amount_cents": 100, "payment_date": "2026-01-02"}), 201)
        self.ok(self.owner.post(f"{url}/cancel", json={"refund_cents": 100}))
        detail = self.ok(self.owner.get(url))
        self.assertEqual(self.authors(detail), ("sahip", "sahip"))
        self.assertEqual((detail["payments"][0]["created_by"], detail["refunds"][0]["created_by"]), ("duzenleyen", "sahip"))
        self.assertEqual({row["type"]: row["created_by"] for row in self.ok(self.owner.get("/api/transactions"))},
                         {"income": "duzenleyen", "expense": "sahip"})


    def test_business_counts_as_shared_while_records_of_others_remain(self):
        """Arayüz ekleyeni yalnızca paylaşılan işletmede yazar; ayrılan üyenin kayıtları da buna dahildir."""
        self.assertIs(self.me(self.register("yalniz"))["is_shared"], False)
        self.ok(self.owner.post("/api/transactions", json=SALE), 201)
        self.ok(self.owner.delete(self.member_url("duzenleyen")))
        self.assertIs(self.me(self.owner)["is_shared"], False)
        self.editor = self.join("ikinci", "editor")
        self.ok(self.editor.post("/api/customers", json={"name": "M"}), 201)
        self.ok(self.owner.delete(self.member_url("ikinci")))
        self.assertIs(self.me(self.owner)["is_shared"], True)


class MigrationTests(MemberCase):
    def test_existing_users_become_admins_of_their_business(self):
        for foreign_keys in ("OFF", "ON"):
            with self.subTest(foreign_keys):
                path = Path(self.path.parent) / f"eski-{foreign_keys}.db"
                with closing(sqlite3.connect(path)) as connection:
                    connection.executescript(old_schema(10))
                    connection.executescript("""
                        INSERT INTO businesses (id, name) VALUES (3, 'Üç'), (4, 'Dört');
                        INSERT INTO users (id, username, password_hash, business_id, session_key, recovery_code_hash, created_at)
                        VALUES (7, 'Ayşe', 'h7', 4, 'k7', 'r7', '2025-01-01 00:00:00'), (9, 'b', 'h9', 3, 'k9', NULL, '2025-01-02 00:00:00');
                        INSERT INTO customers (id, business_id, name) VALUES (1, 3, 'M');
                    """)
                    before = connection.execute("SELECT * FROM users ORDER BY id").fetchall()
                    connection.execute(f"PRAGMA foreign_keys = {foreign_keys}")
                    server_migrate(connection)
                    server_migrate(connection)
                    connection.commit()
                    self.assertEqual(connection.execute("SELECT * FROM users ORDER BY id").fetchall(), before)
                    self.assertEqual(connection.execute("SELECT business_id, user_id, role FROM business_members ORDER BY 1").fetchall(),
                                     [(3, 9, "admin"), (4, 7, "admin")])
                    self.assertEqual(connection.execute("SELECT created_by, updated_by FROM customers").fetchall(), [(None, None)])
                    self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                    connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('c', 'x', 3)")
                    with self.assertRaises(sqlite3.IntegrityError):
                        connection.execute("INSERT INTO users (username, password_hash, business_id) VALUES ('AYşE', 'x', 3)")


def server_migrate(connection):
    from database.init_db import migrate_schema
    migrate_schema(connection)


if __name__ == "__main__":
    unittest.main()
