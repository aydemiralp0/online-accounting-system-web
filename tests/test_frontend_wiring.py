"""Arayüz (app.js / index.html) ile backend API'sinin birbirine bağlı olduğunu doğrular."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "app.js").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "index.html").read_text(encoding="utf-8")


class FrontendWiringTests(unittest.TestCase):
    def test_every_element_id_used_by_app_js_exists_in_index_html(self):
        used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', APP_JS))
        defined = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', INDEX_HTML))
        self.assertEqual(sorted(used - defined), [])

    def test_invoice_management_endpoints_are_reachable_from_the_ui(self):
        expected = {
            "fatura düzenleme (PUT)": r'/api/invoices/\$\{editing\}`,\{method:"PUT"',
            "fatura iptali": r"/api/invoices/\$\{invoice\.id\}/cancel",
            "fatura silme": r'/api/invoices/\$\{invoice\.id\}`,\{method:"DELETE"',
            "fatura PDF": r"/api/reports/invoices/\$\{invoice\.id\}/pdf",
            "fatura CSV": r"/api/reports/invoices/export",
            "işlem CSV": r"/api/reports/transactions/export",
            "özet PDF": r"/api/reports/summary/pdf",
        }
        for label, pattern in expected.items():
            with self.subTest(label):
                self.assertRegex(APP_JS, pattern)

    def test_new_invoice_buttons_do_not_pass_click_event_as_invoice(self):
        self.assertIn('addEventListener("click",()=>openInvoiceDialog())', APP_JS)


if __name__ == "__main__":
    unittest.main()
