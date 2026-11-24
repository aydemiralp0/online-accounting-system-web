"""Populate the SQLite database with rich demo/presentation data for Hesap."""

from datetime import date
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT_DIR = HERE.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.init_db import DB_PATH, SCHEMA_PATH, hash_password, migrate_schema


STARTER_CATEGORIES = [
    ("Hizmet geliri", "income"),
    ("Ürün satışı", "income"),
    ("Diğer gelirler", "income"),
    ("Kira", "expense"),
    ("Faturalar", "expense"),
    ("Ulaşım", "expense"),
    ("Ekipman", "expense"),
    ("Personel", "expense"),
    ("Diğer giderler", "expense"),
]


def ensure_base_setup(connection: sqlite3.Connection) -> int:
    """Ensure schema, default business, demo user, and categories exist."""
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    migrate_schema(connection)
    connection.execute(
        "INSERT INTO businesses (name) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM businesses)",
        ("Atölye İşletmem",),
    )
    business_id = connection.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()[0]
    connection.execute(
        "INSERT OR IGNORE INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
        ("user", hash_password("user"), business_id),
    )
    connection.executemany(
        "INSERT OR IGNORE INTO categories (business_id, name, type) VALUES (?, ?, ?)",
        [(business_id, name, kind) for name, kind in STARTER_CATEGORIES],
    )
    return business_id


def seed_demo_data(db_path: Path = DB_PATH, reset: bool = True) -> dict:
    """Insert 12 months of transactions, customers, invoices, items, and payments."""
    year = date.today().year
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        business_id = ensure_base_setup(connection)

        if reset:
            # Mevcut işletme kayıtlarını temizle (yeniden çalıştırılabilirlik için)
            connection.execute("DELETE FROM invoice_payments WHERE business_id = ?", (business_id,))
            connection.execute("DELETE FROM invoices WHERE business_id = ?", (business_id,))
            connection.execute("DELETE FROM customers WHERE business_id = ?", (business_id,))
            connection.execute("DELETE FROM transactions WHERE business_id = ?", (business_id,))

        # Kategori ID haritasını çıkar
        cat_rows = connection.execute(
            "SELECT id, name, type FROM categories WHERE business_id = ?", (business_id,)
        ).fetchall()
        cat_map = {(r["name"], r["type"]): r["id"] for r in cat_rows}

        # 1. Müşterileri ekle
        demo_customers = [
            ("Anadolu Teknoloji A.Ş.", "iletisim@anadoluteknoloji.com.tr", "0212 555 10 20"),
            ("Marmara Lojistik Ltd.", "muhasebe@marmaralojistik.com", "0216 444 30 40"),
            ("Ege Tasarım Stüdyosu", "info@egetasarim.co", "0232 333 50 60"),
            ("Kuzey Yıldızı Danışmanlık", "finans@kuzeyyildizi.com.tr", "0312 222 70 80"),
            ("Boğaziçi Gıda ve Perakende", "satinalma@bogazicigida.com", "0212 888 90 00"),
            ("Toros Mühendislik Hizmetleri", "proje@torosmuhendislik.com", "0242 777 11 22"),
        ]
        customer_ids = {}
        for name, email, phone in demo_customers:
            cur = connection.execute(
                "INSERT INTO customers (business_id, name, email, phone) VALUES (?, ?, ?, ?)",
                (business_id, name, email, phone),
            )
            customer_ids[name] = cur.lastrowid

        # 2. Yıllık 12 Aylık Düzenli Gelir ve Gider Hareketleri (Chart.js grafikleri için)
        monthly_plan = [
            # (ay, hizmet_geliri_tl, urun_satisi_tl, kira_tl, fatura_tl, personel_tl, ulasim_tl, ekipman_tl)
            (1, 42000, 15000, 18000, 4200, 22000, 2100, 0),
            (2, 38000, 18500, 18000, 4500, 22000, 1950, 6500),
            (3, 51000, 21000, 18000, 3900, 22000, 2400, 0),
            (4, 46500, 14000, 18000, 3600, 22000, 2250, 3200),
            (5, 55000, 24500, 18000, 3400, 24000, 2800, 0),
            (6, 49000, 19000, 18000, 3800, 24000, 2600, 12000),
            (7, 62000, 28000, 20000, 4600, 24000, 3100, 0),
            (8, 58000, 22000, 20000, 4900, 24000, 2900, 4500),
            (9, 67000, 31000, 20000, 4100, 26000, 3300, 0),
            (10, 71000, 26500, 20000, 4300, 26000, 3150, 8900),
            (11, 76000, 34000, 20000, 4800, 26000, 3400, 5400),
            (12, 64000, 29000, 20000, 5100, 26000, 3200, 0),
        ]

        tx_count = 0
        for m, srv_tl, prd_tl, rent_tl, bill_tl, staff_tl, trn_tl, eqp_tl in monthly_plan:
            m_str = f"{year}-{m:02d}"
            entries = [
                ("income", "Hizmet geliri", srv_tl * 100, f"{m_str}-05", f"{m:02d}/{year} Kurumsal Yazılım ve Bakım Hizmetleri"),
                ("income", "Ürün satışı", prd_tl * 100, f"{m_str}-14", f"{m:02d}/{year} Lisans ve Modül Satışları"),
                ("expense", "Kira", rent_tl * 100, f"{m_str}-01", f"{m:02d}/{year} Ofis Kira Ödemesi"),
                ("expense", "Faturalar", bill_tl * 100, f"{m_str}-10", f"{m:02d}/{year} Elektrik, Su ve Fiber İnternet"),
                ("expense", "Personel", staff_tl * 100, f"{m_str}-28", f"{m:02d}/{year} Personel Maaş ve SGK Ödemeleri"),
                ("expense", "Ulaşım", trn_tl * 100, f"{m_str}-18", f"{m:02d}/{year} Şehir İçi Ulaşım ve Yakıt Gideri"),
            ]
            if eqp_tl > 0:
                entries.append(
                    ("expense", "Ekipman", eqp_tl * 100, f"{m_str}-20", f"{m:02d}/{year} Donanım ve Sunucu Ekipmanı Alımı")
                )

            for kind, cat_name, cents, tx_date, desc in entries:
                connection.execute(
                    """
                    INSERT INTO transactions (business_id, category_id, type, amount_cents, transaction_date, description)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (business_id, cat_map[(cat_name, kind)], kind, cents, tx_date, desc),
                )
                tx_count += 1

        # 3. Örnek Faturalar, Kalemleri ve Tahsilatları
        invoices_spec = [
            {
                "customer": "Anadolu Teknoloji A.Ş.",
                "number": f"FTR-{year}-001",
                "issue_date": f"{year}-09-10",
                "due_date": f"{year}-09-25",
                "status": "paid",
                "items": [
                    ("Kurumsal Web Portalı Geliştirme", 1, 2800000),
                    ("Yıllık SSL ve Güvenlik Paketi", 1, 400000),
                ],
                "payments": [
                    (3200000, f"{year}-09-22"),
                ],
            },
            {
                "customer": "Marmara Lojistik Ltd.",
                "number": f"FTR-{year}-002",
                "issue_date": f"{year}-10-01",
                "due_date": f"{year}-10-15",
                "status": "partially_paid",  # Vadesi geçmiş kısmi ödenmiş fatura
                "items": [
                    ("Stok ve Depo Takip Modülü", 1, 3500000),
                    ("El Terminali Entegrasyonu", 3, 500000),
                ],
                "payments": [
                    (2000000, f"{year}-10-10"),
                ],
            },
            {
                "customer": "Ege Tasarım Stüdyosu",
                "number": f"FTR-{year}-003",
                "issue_date": f"{year}-10-05",
                "due_date": f"{year}-10-20",
                "status": "unpaid",  # Vadesi geçmiş ödenmemiş fatura (Gecikmiş)
                "items": [
                    ("UI/UX Tasarım Sistemi Danışmanlığı", 2, 1250000),
                ],
                "payments": [],
            },
            {
                "customer": "Kuzey Yıldızı Danışmanlık",
                "number": f"FTR-{year}-004",
                "issue_date": f"{year}-11-02",
                "due_date": f"{year}-11-18",
                "status": "paid",
                "items": [
                    ("Veritabanı Performans Optimizasyonu", 1, 1850000),
                ],
                "payments": [
                    (1850000, f"{year}-11-08"),
                ],
            },
            {
                "customer": "Boğaziçi Gıda ve Perakende",
                "number": f"FTR-{year}-005",
                "issue_date": f"{year}-11-05",
                "due_date": f"{year}-12-15",
                "status": "partially_paid",
                "items": [
                    ("E-Fatura ve Ön Muhasebe Kurulumu", 1, 2400000),
                    ("Personel Eğitim Paketi (Saat)", 6, 150000),
                ],
                "payments": [
                    (1500000, f"{year}-11-07"),
                ],
            },
            {
                "customer": "Toros Mühendislik Hizmetleri",
                "number": f"FTR-{year}-006",
                "issue_date": f"{year}-11-08",
                "due_date": f"{year}-12-25",
                "status": "unpaid",
                "items": [
                    ("Bulut Sunucu Altyapı Göçü", 1, 2200000),
                    ("Aylık Teknik Destek Paketi", 3, 450000),
                ],
                "payments": [],
            },
        ]

        inv_count = 0
        pay_count = 0
        income_cat_id = cat_map[("Hizmet geliri", "income")]

        for spec in invoices_spec:
            c_id = customer_ids[spec["customer"]]
            cur_inv = connection.execute(
                """
                INSERT INTO invoices (business_id, customer_id, invoice_number, issue_date, due_date, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (business_id, c_id, spec["number"], spec["issue_date"], spec["due_date"], spec["status"]),
            )
            inv_id = cur_inv.lastrowid
            inv_count += 1

            for desc, qty, unit_cents in spec["items"]:
                connection.execute(
                    """
                    INSERT INTO invoice_items (invoice_id, description, quantity, unit_amount_cents)
                    VALUES (?, ?, ?, ?)
                    """,
                    (inv_id, desc, qty, unit_cents),
                )

            for pay_cents, pay_date in spec["payments"]:
                tx_desc = f"Tahsilat: #{spec['number']} - {spec['customer']}"
                cur_tx = connection.execute(
                    """
                    INSERT INTO transactions (business_id, category_id, type, amount_cents, transaction_date, description)
                    VALUES (?, ?, 'income', ?, ?, ?)
                    """,
                    (business_id, income_cat_id, pay_cents, pay_date, tx_desc),
                )
                tx_id = cur_tx.lastrowid
                tx_count += 1

                connection.execute(
                    """
                    INSERT INTO invoice_payments (business_id, invoice_id, amount_cents, payment_date, transaction_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (business_id, inv_id, pay_cents, pay_date, tx_id),
                )
                pay_count += 1

        connection.commit()
        return {
            "business_id": business_id,
            "customers": len(demo_customers),
            "invoices": inv_count,
            "payments": pay_count,
            "transactions": tx_count,
        }
    finally:
        connection.close()


if __name__ == "__main__":
    stats = seed_demo_data()
    print(
        f"Demo verileri başarıyla yüklendi ({DB_PATH}):\n"
        f"  - Müşteriler : {stats['customers']}\n"
        f"  - Faturalar  : {stats['invoices']}\n"
        f"  - Tahsilatlar: {stats['payments']}\n"
        f"  - İşlemler   : {stats['transactions']}\n"
        f"Giriş bilgileri -> Kullanıcı adı: user | Şifre: user"
    )
