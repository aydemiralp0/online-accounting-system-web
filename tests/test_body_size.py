"""İstek gövdesi sınırı: 413 yanıtı, parçalı (chunked) gövde ve izin verilen en büyük CSV (#83)."""

import io
import json
import re
import unittest
from unittest import mock

import server
from hesap.imports import MAX_CSV_LENGTH
from hesap.security import MAX_AUTH_BODY_BYTES, MAX_BODY_BYTES
from tests.test_line_vat import LineVatCase

HEADER = "Tarih;İşlem Türü;Kategori;Açıklama;Tutar (TL);Not\n"
ROW = "2026-02-01;Gelir;Hizmet geliri;Satış;1234,50;"


class UnreadableBody(io.RawIOBase):
    """Fails the test when the application reads the body."""

    def readable(self):
        return True

    def readinto(self, buffer):
        raise AssertionError("gövde okundu")


class BodySizeTests(LineVatCase):
    def setUp(self):
        super().setUp()
        server.clear_rate_limits()
        self.addCleanup(server.clear_rate_limits)

    def declared(self, url, size, method="POST"):
        """A request that only announces its size."""
        return self.client.open(url, method=method, content_type="application/json", environ_overrides={
            "wsgi.input": UnreadableBody(), "CONTENT_LENGTH": str(size)})

    def chunked(self, url, body, method="POST"):
        """As Gunicorn passes a chunked body on: without a length, but the stream ends."""
        return self.client.open(url, method=method, content_type="application/json", input_stream=io.BytesIO(body),
                                headers={"Transfer-Encoding": "chunked"}, environ_overrides={"wsgi.input_terminated": True})

    def assert_too_large(self, response):
        self.assertEqual(response.status_code, 413, response.get_data(as_text=True)[:200])
        self.assertEqual(response.get_json(), {"error": "Gönderilen veri çok büyük."})

    def write_urls(self):
        for rule in server.app.url_map.iter_rules():
            for method in rule.methods & {"POST", "PUT", "DELETE"}:
                yield method, re.sub("<.*?>", "1", rule.rule)

    def test_announced_size_is_rejected_on_every_endpoint_without_reading(self):
        tried = 0
        for method, url in self.write_urls():
            limit = MAX_AUTH_BODY_BYTES if url.startswith("/api/auth/") else MAX_BODY_BYTES
            with self.subTest(method=method, url=url):
                self.assert_too_large(self.declared(url, limit + 1, method))
                tried += 1
        self.assertGreater(tried, 25)

    def test_chunked_body_is_rejected_on_every_endpoint_that_reads_it(self):
        """Werkzeug sınırdaki parçalı gövdeyi hatasız kesiyordu; yarım JSON 400 alırdı."""
        body = b'{"username": "' + b"x" * MAX_AUTH_BODY_BYTES + b'"}'
        with mock.patch.dict(server.app.config, {"MAX_CONTENT_LENGTH": MAX_AUTH_BODY_BYTES}):
            for method, url in self.write_urls():
                if method == "DELETE" or url in ("/api/auth/logout",):
                    continue  # bu uçlar gövdeyi hiç okumaz
                with self.subTest(method=method, url=url):
                    self.assert_too_large(self.chunked(url, body, method))

    def test_auth_limit_does_not_depend_on_the_general_one(self):
        body = json.dumps({"username": "x" * MAX_AUTH_BODY_BYTES, "password": "y"}).encode()
        for url in ("/api/auth/login", "/api/auth/register", "/api/auth/recover"):
            with self.subTest(url):
                self.assert_too_large(self.client.post(url, data=body, content_type="application/json"))
                self.assert_too_large(self.chunked(url, body))

    def test_small_chunked_body_still_works(self):
        self.ok(self.chunked("/api/customers", json.dumps({"name": "Işık"}).encode()), 201)

    def test_longest_valid_credentials_fit(self):
        # Her karakter vekil çiftiyle 12 bayta kadar çıkar.
        body = json.dumps({"username": "a" * 40, "recovery_code": "0000-0000-0000-0000", "new_password": "😀" * 128})
        response = self.client.post("/api/auth/recover", data=body, content_type="application/json")
        self.assertEqual(response.status_code, 403)

    def test_largest_csv_file_is_accepted(self):
        for character, escaped in (("ş", True), ("ş", False), ("😀", False), ('""', False), ("\u0001", False)):
            with self.subTest(character=character, escaped=escaped):
                space = MAX_CSV_LENGTH - len(HEADER) - len(ROW) - 2
                note = f'"{character * (space // len(character))}"'
                csv = HEADER + ROW + note
                csv += "\n" * (MAX_CSV_LENGTH - len(csv))
                self.assertEqual(len(csv), MAX_CSV_LENGTH)
                body = json.dumps({"csv": csv}, ensure_ascii=escaped).encode()
                with mock.patch("csv.reader", side_effect=ValueError("okundu")):  # sütun uzunluğu sınırı burada denenmiyor
                    response = self.client.post("/api/imports/transactions/preview", data=body, content_type="application/json")
                self.assertEqual((response.status_code, response.get_json()), (400, {"error": "okundu"}), len(body))

    def test_largest_csv_file_with_many_columns_is_read(self):
        cell = "ş" * 100_000
        csv = HEADER + ROW + "\n"
        while len(csv) + len(ROW) + len(cell) + 1 <= MAX_CSV_LENGTH:
            csv += ROW + cell + "\n"
        csv += "\n" * (MAX_CSV_LENGTH - len(csv))
        body = json.dumps({"csv": csv}).encode()
        self.assertGreater(len(body), 29_000_000)
        rows = self.ok(self.client.post("/api/imports/transactions/preview", data=body, content_type="application/json"))["rows"]
        self.assertEqual((len(rows), {row["error"] for row in rows}), (csv.count(cell) + 1, {None}))
        self.assertEqual(self.client.post("/api/imports/transactions/preview", json={"csv": csv + "\n"}).get_json(),
                         {"error": "Dosya çok büyük; daha küçük dosyalara bölün."})


if __name__ == "__main__":
    unittest.main()
