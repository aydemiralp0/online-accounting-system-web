"""Veritabanının saklayamadığı metinler ve sayılar: hiçbir uç 500 veya Python/SQLite hata metni döndürmemeli (#81)."""

from contextlib import closing
import copy
import inspect
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import server
from tests.helpers import sign_in

SCHEMA_PATH = ROOT_DIR / "database" / "schema.sql"
INVALID_TEXT = "Gönderilen metin geçersiz bir Unicode veya kontrol karakteri içeriyor."
WRONG_LOGIN = "Kullanıcı adı veya şifre hatalı."
WRONG_CODE = "Kullanıcı adı veya kurtarma kodu hatalı."
WRONG_INVITE = "Davet kodu geçersiz, kullanılmış veya süresi dolmuş."
WRONG_PASSWORD = "Mevcut şifre hatalı."
BAD_NEW_PASSWORD = "Şifre geçersiz bir karakter içeriyor."
PASSWORD = "eski_sifre_123"
TOO_BIG = 2**63  # SQLite tam sayıları 64 bittir

TRANSACTION = {"type": "income", "description": "Satış", "category": "Hizmet geliri", "cents": 100, "date": "2026-01-01"}
BILLING = {"address": "Deneme Sokak No: 1\nAnkara", "tax_office": "Çankaya", "tax_number": "1234567890"}
CUSTOMER = {"name": "Yeni müşteri", "email": "yeni@example.com", "phone": "555", **BILLING}
INVOICE = {
    "customer_id": 1, "issue_date": "2026-01-01", "due_date": "2026-01-31",
    "items": [{"description": "İlk", "quantity_milli": 1000, "unit": "saat", "unit_amount_cents": 100, "vat_rate": 20},
              {"description": "İkinci", "quantity_milli": 2000, "unit_amount_cents": 50, "vat_rate": 10}],
}

# JSON gövdesi okuyan uçlar ve geçerli birer gövde. Yeni uç buraya (veya aşağıdaki iki listeye) eklenmelidir.
JSON_ENDPOINTS = {
    ("POST", "/api/transactions"): TRANSACTION,
    ("PUT", "/api/transactions/<int:transaction_id>"): TRANSACTION,
    ("POST", "/api/transactions/import"): [TRANSACTION, TRANSACTION],
    ("POST", "/api/imports/transactions/preview"): {"csv": "Tarih;Tür;Kategori;Açıklama;Tutar\n2026-01-01;Gelir;Diğer;X;1"},
    ("POST", "/api/imports/transactions"): {"records": [TRANSACTION, TRANSACTION]},
    ("POST", "/api/imports/customers/preview"): {"csv": "Ad\nYeni"},
    ("POST", "/api/imports/customers"): {"records": [CUSTOMER, CUSTOMER]},
    ("PUT", "/api/business"): {"name": "Yeni işletme", "invoice_prefix": "ABC", **BILLING},
    ("POST", "/api/customers"): CUSTOMER,
    ("PUT", "/api/customers/<int:customer_id>"): CUSTOMER,
    ("POST", "/api/invoices"): INVOICE,
    ("PUT", "/api/invoices/<int:invoice_id>"): INVOICE,
    ("POST", "/api/invoices/<int:invoice_id>/payments"): {
        "amount_cents": 10, "payment_date": "2026-01-02", "category_id": 1},
    ("POST", "/api/invoices/<int:invoice_id>/refunds"): {"amount_cents": 10, "refund_date": "2026-01-02"},
    ("POST", "/api/invoices/<int:invoice_id>/cancel"): {"refund_cents": 0},
    ("POST", "/api/categories"): {"name": "Danışmanlık", "type": "income"},
    ("PUT", "/api/categories/<int:category_id>"): {"name": "Danışmanlık", "type": "income"},
    ("PUT", "/api/members/<int:user_id>"): {"role": "editor"},
    ("POST", "/api/invites"): {"role": "editor"},
    ("POST", "/api/businesses/join"): {"code": "0000-0000-0000-0000"},
    ("POST", "/api/businesses/switch"): {"business_id": 1},
}
# Kimlik doğrulama uçları kendi mesajlarını korur: alan -> (durum kodu, mesaj).
AUTH_ENDPOINTS = {
    ("POST", "/api/auth/login"): (
        {"username": "test", "password": PASSWORD},
        {"username": (401, WRONG_LOGIN), "password": (401, WRONG_LOGIN)}),
    ("POST", "/api/auth/register"): (
        {"username": "yeni", "password": PASSWORD, "invite_code": "0000-0000-0000-0000"},
        {"username": (400, "Kullanıcı adı 3–40 karakter olmalı; İngilizce harf, sayı veya _ kullanın."),
         "password": (400, BAD_NEW_PASSWORD), "invite_code": (400, WRONG_INVITE)}),
    ("POST", "/api/auth/password"): (
        {"current_password": PASSWORD, "new_password": "yeni_sifre_123"},
        {"current_password": (403, WRONG_PASSWORD), "new_password": (400, BAD_NEW_PASSWORD)}),
    ("POST", "/api/auth/recovery-code"): (
        {"current_password": PASSWORD}, {"current_password": (403, WRONG_PASSWORD)}),
    ("POST", "/api/auth/recover"): (
        {"username": "test", "recovery_code": "0000-0000-0000-0000", "new_password": "yeni_sifre_123"},
        {"username": (403, WRONG_CODE), "recovery_code": (403, WRONG_CODE), "new_password": (400, BAD_NEW_PASSWORD)}),
}
ENDPOINTS_WITHOUT_BODY = {
    ("POST", "/api/auth/logout"),
    ("DELETE", "/api/categories/<int:category_id>"),
    ("DELETE", "/api/customers/<int:customer_id>"),
    ("DELETE", "/api/invoices/<int:invoice_id>"),
    ("DELETE", "/api/invoices/<int:invoice_id>/payments/<int:payment_id>"),
    ("DELETE", "/api/invoices/<int:invoice_id>/refunds/<int:refund_id>"),
    ("DELETE", "/api/transactions/<int:transaction_id>"),
    ("DELETE", "/api/members/<int:user_id>"),
    ("DELETE", "/api/members/me"),
    ("DELETE", "/api/invites/<int:invite_id>"),
}


def text_paths(value, path=()):
    """Path of every string in a JSON value."""
    if isinstance(value, str):
        yield path
    elif isinstance(value, (dict, list)):
        for key, child in value.items() if isinstance(value, dict) else enumerate(value):
            yield from text_paths(child, (*path, key))


def with_text(body, path, change):
    body = copy.deepcopy(body)
    parent = body
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = change(parent[path[-1]])
    return body


def invalid_bodies(body):
    """(label, body) with a bad character in every text, in an unknown nested field and in a key."""
    for path in text_paths(body):
        for bad in ("\ud800", "\udc00", "\0"):
            yield (path, bad), with_text(body, path, lambda text, bad=bad: text + bad)
        yield (path, "yalnız"), with_text(body, path, lambda _: "\ud800")
        yield (path, "başta"), with_text(body, path, lambda text: "\0" + text)
    target = (0,) if isinstance(body, list) else ()
    for label, extra in (("iç içe", {"ek": [1, {"alt": [None, "\ud800"]}]}), ("anahtar", {"ek": {"\ud800": 1}})):
        changed = copy.deepcopy(body)
        (changed[target[0]] if target else changed).update(extra)
        yield label, changed


def url_of(rule, record_id=1):
    return re.sub(r"<int:\w+>", str(record_id), rule)


class InvalidTextCase(unittest.TestCase):
    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(os.remove, path)
        self.db_path = server.DB_PATH = Path(path)
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            self.business_id = connection.execute("INSERT INTO businesses (name) VALUES ('Test')").lastrowid
            connection.execute(
                "INSERT INTO users (username, password_hash, business_id, session_key) VALUES ('test', ?, ?, 'anahtar')",
                (server.hash_password(PASSWORD), self.business_id))
            server.starter_categories(connection, self.business_id)
            connection.commit()
        server.app.config["TESTING"] = True
        server.clear_rate_limits()
        self.addCleanup(server.clear_rate_limits)
        self.client = server.app.test_client()
        sign_in(self.client, self.business_id)

    def add_records(self):
        """Customer, invoice and transaction, each with id 1."""
        for url, body in (("/api/customers", CUSTOMER), ("/api/invoices", INVOICE),
                          ("/api/transactions", TRANSACTION)):
            res = self.client.post(url, json=body)
            self.assertEqual((res.status_code, res.get_json()["id"]), (201, 1))

    def dump(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            return list(connection.iterdump())

    def error(self, response, status):
        self.assertEqual(response.status_code, status, response.data[:300])
        self.assertEqual(list(response.get_json()), ["error"])
        return response.get_json()["error"]


class InvalidBodyTests(InvalidTextCase):
    def test_every_writing_endpoint_is_listed(self):
        rules = {(method, rule.rule): server.app.view_functions[rule.endpoint]
                 for rule in server.app.url_map.iter_rules() if rule.rule.startswith("/api/")
                 for method in rule.methods - {"HEAD", "OPTIONS"}}
        with_body = JSON_ENDPOINTS.keys() | AUTH_ENDPOINTS.keys()
        self.assertEqual({key for key in rules if key[0] != "GET"}, with_body | ENDPOINTS_WITHOUT_BODY,
                         "yeni ucu bu dosyadaki listelerden birine ekleyin")
        reading = {key for key, view in rules.items() if "get_json" in inspect.getsource(inspect.unwrap(view))}
        self.assertEqual(reading, with_body)

    def test_invalid_characters_are_rejected_everywhere(self):
        self.add_records()
        before = self.dump()
        for (method, rule), body in JSON_ENDPOINTS.items():
            for label, bad_body in invalid_bodies(body):
                with self.subTest(method=method, rule=rule, label=ascii(label)):
                    res = self.client.open(url_of(rule), method=method, json=bad_body)
                    self.assertEqual(self.error(res, 400), INVALID_TEXT)
                    self.assertEqual(self.dump(), before)

    def test_import_into_an_empty_ledger_is_rejected_as_a_whole(self):
        before = self.dump()
        for label, body in invalid_bodies([TRANSACTION, TRANSACTION]):
            with self.subTest(ascii(label)):
                self.assertEqual(self.error(self.client.post("/api/transactions/import", json=body), 400), INVALID_TEXT)
                self.assertEqual(self.dump(), before)

    def test_undecoded_surrogate_bytes_are_rejected_too(self):
        for raw in (b"\xed\xa0\x80", b"\xed\xa0\xbd\xed\xb8\x80"):  # UTF-8'de geçersiz: tek vekil ve vekil çifti
            res = self.client.post("/api/customers", data=b'{"name":"' + raw + b'"}', content_type="application/json")
            self.assertEqual(self.error(res, 400), INVALID_TEXT)
        res = self.client.post("/api/customers", data=b'{"name":"\xff"}', content_type="application/json")
        self.assertEqual(self.error(res, 400), "İstek gövdesi geçersiz.")

    def test_session_is_checked_first(self):
        for (method, rule), body in JSON_ENDPOINTS.items():
            with self.subTest(method=method, rule=rule):
                bad_body = next(invalid_bodies(body))[1]
                res = server.app.test_client().open(url_of(rule), method=method, json=bad_body)
                self.assertEqual(self.error(res, 401), "Oturum açmanız gerekiyor.")

    def test_auth_endpoints_keep_their_own_answers(self):
        before = self.dump()
        for (method, rule), (body, expected) in AUTH_ENDPOINTS.items():
            self.assertEqual(set(body), set(expected))
            for field, (status, message) in expected.items():
                for bad in ("\ud800", body[field] + "\udc00"):
                    if field in ("password", "new_password") and len(bad) < 8 and status == 400:
                        continue  # kısa şifrede uzunluk kuralı daha önce gelir
                    with self.subTest(rule=rule, field=field, bad=ascii(bad)):
                        server.clear_rate_limits()
                        client = server.app.test_client()
                        sign_in(client, self.business_id)
                        res = client.open(rule, method=method, json={**body, field: bad})
                        self.assertEqual(self.error(res, status), message)
                        self.assertEqual(self.dump(), before)

    def test_too_deep_nesting_is_an_invalid_body(self):
        self.add_records()
        before = self.dump()
        long = ("[" * 100_000, "[" * 100_000 + "]" * 100_000, '{"name":' * 100_000 + "1" + "}" * 100_000)
        # Giriş uçlarında gövde sınırı 16 KB'tır (#83): daha uzunu okunmaz, sınıra sığan en derin gövde ise yine 400 alır.
        short = ("[" * 16_000, "[" * 8_000 + "]" * 8_000)
        for method, rule in AUTH_ENDPOINTS:
            for body in long:
                with self.subTest(method=method, rule=rule, body=body[:9], too_large=True):
                    res = self.client.open(rule, method=method, data=body, content_type="application/json")
                    self.assertEqual(self.error(res, 413), "Gönderilen veri çok büyük.")
        for (method, rule) in [*JSON_ENDPOINTS, *AUTH_ENDPOINTS]:
            for body in short if (method, rule) in AUTH_ENDPOINTS else long:
                with self.subTest(method=method, rule=rule, body=body[:9]):
                    server.clear_rate_limits()
                    res = self.client.open(url_of(rule), method=method, data=body, content_type="application/json")
                    expected = "Kayıt listesi geçersiz." if rule.endswith("/import") else "İstek gövdesi geçersiz."
                    self.assertEqual(self.error(res, 400), expected)
        self.assertEqual(self.dump(), before)

    def test_nesting_that_json_accepts_is_searched_completely(self):
        for depth in (900, 2000):
            for text, status in (('"\\ud800"', 400), ('"tamam"', 201)):
                with self.subTest(depth=depth, text=text):
                    data = '{"name":"Derin","ek":' + "[" * depth + text + "]" * depth + "}"
                    res = self.client.post("/api/customers", data=data, content_type="application/json")
                    self.assertEqual(res.status_code, status, res.data[:200])


class LoginLimitTests(InvalidTextCase):
    def attempts(self, username, password):
        """(status, body) of repeated wrong logins until just after the limit, and the counters left behind."""
        server.clear_rate_limits()
        client = server.app.test_client()
        answers = []
        for _ in range(server.AUTH_RATE_LIMIT_MAX_ATTEMPTS + 1):
            res = client.post("/api/auth/login", json={"username": username, "password": password})
            answers.append((res.status_code, res.data, res.headers.get("Set-Cookie")))
        return answers, sorted(len(times) for times in server._AUTH_ATTEMPTS.values())

    def test_invalid_username_looks_and_counts_like_an_unknown_one(self):
        unknown = self.attempts("yok", "x")
        self.assertEqual([answer[0] for answer in unknown[0]], [401] * server.AUTH_RATE_LIMIT_MAX_ATTEMPTS + [429])
        for username, password in (("\ud800", "x"), ("test\ud800", PASSWORD), ("yok\udc00", "\ud800"), ("test", "\ud800")):
            with self.subTest(username=ascii(username), password=ascii(password)):
                self.assertEqual(self.attempts(username, password), unknown)

    def test_invalid_username_does_no_extra_hashing(self):
        calls = []
        with mock.patch.object(server, "check_password", lambda *args: calls.append(args)):
            for username in ("yok", "\ud800", "test\ud800"):
                self.client.post("/api/auth/login", json={"username": username, "password": "x"})
        self.assertEqual(calls, [])


class ValidTextTests(InvalidTextCase):
    TEXTS = ("😀 👩‍👩‍👧 🇹🇷", "e\u0301 a\u0308", "ğüşöçıİĞÜŞÖÇ", "中文 العربية", "\U0010ffff", "\ufffd")

    def test_valid_text_is_stored_unchanged(self):
        for text in self.TEXTS:
            with self.subTest(ascii(text)):
                res = self.client.post("/api/customers", json={"name": text})
                self.assertEqual((res.status_code, res.get_json()["name"]), (201, text))
                res = self.client.post("/api/transactions", json={**TRANSACTION, "description": text})
                self.assertEqual((res.status_code, res.get_json()["description"]), (201, text))
                found = self.client.get("/api/customers", query_string={"q": text}).get_json()
                self.assertEqual([row["name"] for row in found], [text])

    def test_escaped_and_literal_surrogate_pairs_are_one_character(self):
        for data in (b'{"name":"\\ud83d\\ude00"}', '{"name":"😀"}'.encode(), '{"name":"😀"}'.encode("utf-16")):
            res = self.client.post("/api/customers", data=data, content_type="application/json")
            self.assertEqual((res.status_code, res.get_json()["name"]), (201, "😀"))
        self.assertEqual(self.client.post("/api/customers", data=json.dumps({"name": "\ude00\ud83d"}),
                                          content_type="application/json").status_code, 400)


class QueryParameterTests(InvalidTextCase):
    BAD_VALUES = ("%ED%A0%80", "%FF", "%00", "a%00", "%00a", "9" * 5000)
    # Süzgeç -> geçersiz değere beklenen yanıt (200: hata yok, hiçbir kayıt eşleşmez).
    FILTERS = {
        "/api/transactions": {"q": 200, "type": 400, "category_id": 400, "month": 400, "limit": 400, "page": 400},
        "/api/customers": {"q": 200, "limit": 400, "page": 400},
        "/api/invoices": {"q": 200, "status": 400, "customer_id": 400, "month": 400, "due_from": 400, "due_to": 400,
                          "limit": 400, "page": 400},
        "/api/categories": {"type": 400},
        "/api/reports/transactions/export": {"q": 200, "type": 400, "category_id": 400, "month": 400},
        "/api/reports/invoices/export": {"q": 200, "status": 400, "customer_id": 400, "month": 400, "due_from": 400,
                                         "due_to": 400},
    }

    def setUp(self):
        super().setUp()
        self.add_records()

    def records(self, response):
        """Number of records in a list or CSV answer."""
        return len(response.get_json()) if response.is_json else len(response.get_data(as_text=True).splitlines()) - 1

    def test_undecodable_values_and_nul(self):
        for url, filters in self.FILTERS.items():
            self.assertGreater(self.records(self.client.get(url)), 0)
            for name, status in filters.items():
                for value in self.BAD_VALUES:
                    # Çok uzun bir numara geçerli bir süzgeçtir; yalnızca hiçbir kayıtla eşleşmez.
                    is_unknown_id = value.isdigit() and name in ("category_id", "customer_id")
                    with self.subTest(url=url, name=name, value=value[:12]):
                        res = self.client.get(f"{url}?{name}={value}")
                        if status == 200 or is_unknown_id:
                            self.assertEqual((res.status_code, self.records(res)), (200, 0))
                        else:
                            self.assertNotRegex(self.error(res, 400), "codec|int|str|digits")

    def test_period_parameters_fall_back_to_today(self):
        for url in ("/api/dashboard/summary", "/api/reports/summary/pdf"):
            for name in ("year", "month"):
                for value in self.BAD_VALUES:
                    with self.subTest(url=url, name=name, value=value[:12]):
                        self.assertEqual(self.client.get(f"{url}?{name}={value}").status_code, 200)

    def test_move_to(self):
        before = self.dump()
        for value in self.BAD_VALUES:
            with self.subTest(value[:12]):
                res = self.client.delete(f"/api/categories/1?move_to={value}")
                self.assertEqual(self.error(res, 400), "Kayıtlar aynı türdeki başka bir kategoriye taşınabilir.")
        self.assertEqual(self.dump(), before)

    def test_very_long_search_matches_nothing(self):
        """SQLite 50.000 bayttan uzun LIKE kalıbında hata verir."""
        for url, filters in self.FILTERS.items():
            for text in ("a" * 60_000, "_" * 30_000, "ş" * 30_000) if "q" in filters else ():
                with self.subTest(url=url, text=text[0]):
                    res = self.client.get(url, query_string={"q": text})
                    self.assertEqual((res.status_code, self.records(res)), (200, 0))


class BigNumberTests(InvalidTextCase):
    """SQLite 64 bite sığmayan sayıda OverflowError verir; bu, ValueError değildir."""

    def test_record_ids_in_the_address_are_simply_not_found(self):
        self.add_records()
        self.assertEqual(self.client.post("/api/invoices/1/payments", json={
            "amount_cents": 10, "payment_date": "2026-01-02"}).status_code, 201)
        before, checked = self.dump(), 0
        for rule in server.app.url_map.iter_rules():
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                for name in rule.arguments:
                    url = url_of(rule.rule.replace(f"<int:{name}>", str(TOO_BIG)))
                    with self.subTest(method=method, url=url):
                        res = self.client.open(url, method=method, json=JSON_ENDPOINTS.get((method, rule.rule)))
                        self.assertIn("bulunamadı", self.error(res, 404))
                        self.assertEqual(server.app.test_client().open(url, method=method).status_code, 401)
                        checked += 1
        self.assertGreater(checked, 10)
        self.assertEqual(self.dump(), before)

    def test_numbers_in_the_body(self):
        self.add_records()
        before = self.dump()
        payment = JSON_ENDPOINTS["POST", "/api/invoices/<int:invoice_id>/payments"]
        requests = [
            ("POST", "/api/invoices", {**INVOICE, "customer_id": TOO_BIG}),
            ("PUT", "/api/invoices/1", {**INVOICE, "customer_id": TOO_BIG}),
            ("POST", "/api/invoices", {**INVOICE, "vat_rate": TOO_BIG}),
            ("POST", "/api/transactions", {**TRANSACTION, "cents": TOO_BIG}),
            ("POST", "/api/invoices/1/payments", {**payment, "amount_cents": TOO_BIG}),
            ("POST", "/api/invoices/1/payments", {**payment, "category_id": TOO_BIG}),
        ]
        requests += [("POST", "/api/invoices", with_text(INVOICE, ("items", 0, field), lambda _: TOO_BIG))
                     for field in ("quantity_milli", "unit", "unit_amount_cents", "vat_rate")]
        for method, url, body in requests:
            with self.subTest(method=method, url=url, body=body):
                self.error(self.client.open(url, method=method, json=body), 400)
        self.assertEqual(self.dump(), before)


if __name__ == "__main__":
    unittest.main()
