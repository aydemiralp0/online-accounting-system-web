"""Automated tests for the demo seed script (database/seed_demo.py)."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.seed_demo import seed_demo_data
import server


class SeedDemoTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_db_fd, self.temp_db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.temp_db_fd)
        server.DB_PATH = Path(self.temp_db_path)
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()

    def tearDown(self):
        try:
            if os.path.exists(self.temp_db_path):
                os.remove(self.temp_db_path)
        except OSError:
            pass

    def test_seed_demo_populates_all_modules_and_is_idempotent(self):
        """Seed scripti tüm tabloları doldurmalı ve tekrar çalıştırıldığında verileri temizleyip kurmalı."""
        stats1 = seed_demo_data(Path(self.temp_db_path), reset=True)
        self.assertEqual(stats1["customers"], 6)
        self.assertEqual(stats1["invoices"], 6)
        self.assertGreaterEqual(stats1["transactions"], 70)

        # İkinci kez çalıştırıldığında (idempotency kontrolü) sayı ikiye katlanmamalı
        stats2 = seed_demo_data(Path(self.temp_db_path), reset=True)
        self.assertEqual(stats2["customers"], 6)
        self.assertEqual(stats2["invoices"], 6)
        self.assertEqual(stats2["transactions"], stats1["transactions"])

        # Oturum açıp Dashboard API'den tüm 12 ayın dolu geldiğini doğrula
        with self.client.session_transaction() as sess:
            sess["business_id"] = stats2["business_id"]
            sess["username"] = "user"

        res = self.client.get("/api/dashboard/summary")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(len(data["charts"]["monthly_series"]), 12)
        self.assertTrue(all(m["income_cents"] > 0 for m in data["charts"]["monthly_series"]))
        self.assertGreater(data["cards"]["pending_receivables_cents"], 0)


if __name__ == "__main__":
    unittest.main()
