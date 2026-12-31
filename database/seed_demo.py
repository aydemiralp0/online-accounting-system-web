"""Populate the SQLite database with rich demo/presentation data for Hesap."""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT_DIR = HERE.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.backup import BackupError, backup_database
from database.init_db import (
    DB_PATH, DEMO_PASSWORD, DEMO_USERNAME, SCHEMA_PATH,
    check_password, count_used_numbers, hash_password, migrate_schema, starter_categories,
)
from hesap.billing import store_parties


TURKEY_TIME = timezone(timedelta(hours=3))  # Türkiye 2016'dan beri sabit UTC+3 kullanıyor

# Silme sırası yabancı anahtarlara göredir; fatura kalemleri faturayla birlikte silinir.
RECORD_TABLES = ("invoice_refunds", "invoice_payments", "invoices", "customers", "transactions")


class SeedError(Exception):
    """The script stopped without changing any record; the message is for the user."""


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    migrate_schema(connection)
    connection.commit()
    connection.execute("PRAGMA foreign_keys = ON")  # migrate_schema kapatır


def ensure_demo_account(connection: sqlite3.Connection) -> int:
    """Return the business that only the demo user belongs to, creating what is missing.

    Demo data never goes into another account: the first business in the file may
    belong to a real user, and somebody may have registered the name themselves.
    A business that the demo user shares with others is not touched either.
    """
    user = connection.execute(
        "SELECT id, password_hash FROM users WHERE username = ?", (DEMO_USERNAME,)
    ).fetchone()
    if user is not None and not check_password(user["password_hash"], DEMO_PASSWORD):
        raise SeedError(
            f"'{DEMO_USERNAME}' adlı hesabın şifresi demo şifresi değil; bu gerçek bir hesap olabilir. "
            "Hiçbir kayıt değiştirilmedi."
        )
    user_id = user["id"] if user else connection.execute(
        "INSERT INTO users (username, password_hash, session_key) VALUES (?, ?, ?)",
        (DEMO_USERNAME, hash_password(DEMO_PASSWORD), secrets.token_hex(16)),
    ).lastrowid
    own = connection.execute(
        """
        SELECT business_id FROM business_members m WHERE user_id = ? AND NOT EXISTS (
            SELECT 1 FROM business_members other WHERE other.business_id = m.business_id AND other.user_id <> m.user_id
        ) ORDER BY rowid LIMIT 1
        """, (user_id,)
    ).fetchone()
    if own is not None:
        business_id = own["business_id"]
    else:
        business_id = connection.execute("INSERT INTO businesses (name) VALUES (?)", ("Atölye İşletmem",)).lastrowid
        connection.execute(
            "INSERT INTO business_members (business_id, user_id, role) VALUES (?, ?, 'admin')", (business_id, user_id))
    connection.execute("UPDATE users SET business_id = ? WHERE id = ?", (business_id, user_id))
    starter_categories(connection, business_id)
    return business_id


def has_records(connection: sqlite3.Connection, business_id: int) -> bool:
    return any(
        connection.execute(f"SELECT 1 FROM {table} WHERE business_id = ? LIMIT 1", (business_id,)).fetchone()
        for table in RECORD_TABLES
    )


def seed_demo_data(db_path: Path = DB_PATH, reset: bool = False) -> dict:
    """Insert 12 months of transactions, customers, invoices, items, and payments.

    Raises ``SeedError`` when the demo business already has records, unless
    ``reset`` is set; then the database is backed up before they are deleted.
    """
    year = datetime.now(TURKEY_TIME).year
    backup_path = None
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        ensure_schema(connection)
        # Kontrol, yedek ve silme arasında başka bir işlem yazamasın.
        connection.execute("BEGIN IMMEDIATE")
        business_id = ensure_demo_account(connection)

        if has_records(connection, business_id):
            if not reset:
                raise SeedError(
                    "Demo işletmesinde kayıt var; hiçbir şey silinmedi. "
                    "Kayıtları silip örnek veriyi yeniden yüklemek için komutu --reset ile çalıştırın "
                    "(önce otomatik yedek alınır)."
                )
            backup_path = backup_database(db_path)
            for table in RECORD_TABLES:
                connection.execute(f"DELETE FROM {table} WHERE business_id = ?", (business_id,))
            connection.execute("DELETE FROM invoice_counters WHERE business_id = ?", (business_id,))

        # Kategori ID haritasını çıkar
        cat_rows = connection.execute(
            "SELECT id, name, type FROM categories WHERE business_id = ?", (business_id,)
        ).fetchall()
        cat_map = {(r["name"], r["type"]): r["id"] for r in cat_rows}

        # Fatura bilgileri uydurmadır; kullanıcının girdiği bilgilerin üzerine yazılmaz.
        connection.execute(
            """
            UPDATE businesses SET address = ?, tax_office = ?, tax_number = ?
            WHERE id = ? AND address = '' AND tax_office = '' AND tax_number = ''
            """,
            ("Örnek Mahallesi Deneme Sokak No: 0\nKadıköy / İstanbul", "Örnek", "1234567890", business_id),
        )

        # 1. Müşterileri ekle
        demo_customers = [
            ("Anadolu Teknoloji A.Ş.", "iletisim@anadoluteknoloji.com.tr", "0212 555 10 20",
             "Örnek Mahallesi Deneme Sokak No: 1\nÇankaya / Ankara", "Örnek", "1111111111"),
            ("Marmara Lojistik Ltd.", "muhasebe@marmaralojistik.com", "0216 444 30 40",
             "Örnek Mahallesi Deneme Sokak No: 2\nTuzla / İstanbul", "Örnek", "2222222222"),
            ("Ege Tasarım Stüdyosu", "info@egetasarim.co", "0232 333 50 60",
             "Örnek Mahallesi Deneme Sokak No: 3\nKonak / İzmir", "Örnek", "33333333333"),
            ("Kuzey Yıldızı Danışmanlık", "finans@kuzeyyildizi.com.tr", "0312 222 70 80",
             "Örnek Mahallesi Deneme Sokak No: 4\nÇankaya / Ankara", "Örnek", "4444444444"),
            ("Boğaziçi Gıda ve Perakende", "satinalma@bogazicigida.com", "0212 888 90 00",
             "Örnek Mahallesi Deneme Sokak No: 5\nBeşiktaş / İstanbul", "Örnek", "5555555555"),
            ("Toros Mühendislik Hizmetleri", "proje@torosmuhendislik.com", "0242 777 11 22",
             "Örnek Mahallesi Deneme Sokak No: 6\nMuratpaşa / Antalya", "Örnek", "6666666666"),
        ]
        customer_ids = {}
        for customer in demo_customers:
            cur = connection.execute(
                "INSERT INTO customers (business_id, name, email, phone, address, tax_office, tax_number) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (business_id, *customer),
            )
            customer_ids[customer[0]] = cur.lastrowid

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
        # Kalemler: (açıklama, binde bir miktar, birim, KDV hariç birim fiyat, KDV oranı); oranlar örnektir.
        invoices_spec = [
            {
                "customer": "Anadolu Teknoloji A.Ş.",
                "number": f"FTR-{year}-001",
                "issue_date": f"{year}-09-10",
                "due_date": f"{year}-09-25",
                "status": "paid",
                "items": [
                    ("Kurumsal Web Portalı Geliştirme", 1000, "adet", 2800000, 0),
                    ("Yıllık SSL ve Güvenlik Paketi", 1000, "adet", 400000, 0),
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
                    ("Stok ve Depo Takip Modülü", 1000, "adet", 3500000, 20),
                    ("El Terminali Entegrasyonu", 3000, "adet", 500000, 10),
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
                    ("UI/UX Tasarım Sistemi Danışmanlığı", 12500, "saat", 200000, 20),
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
                    ("Veritabanı Performans Optimizasyonu", 1000, "adet", 1850000, 0),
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
                    ("E-Fatura ve Ön Muhasebe Kurulumu", 1000, "adet", 2400000, 20),
                    ("Personel Eğitim Paketi", 6000, "saat", 150000, 10),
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
                    ("Bulut Sunucu Altyapı Göçü", 1000, "adet", 2200000, 20),
                    ("Aylık Teknik Destek Paketi", 3000, "ay", 450000, 10),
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
            store_parties(connection, inv_id)
            inv_count += 1

            for desc, quantity_milli, unit, unit_cents, vat_rate in spec["items"]:
                connection.execute(
                    """
                    INSERT INTO invoice_items (invoice_id, description, quantity_milli, unit, unit_amount_cents, vat_rate)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (inv_id, desc, quantity_milli, unit, unit_cents, vat_rate),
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

        count_used_numbers(connection)  # yeni faturalar örnek numaralardan sonra gelsin
        connection.commit()
        return {
            "business_id": business_id,
            "customers": len(demo_customers),
            "invoices": inv_count,
            "payments": pay_count,
            "transactions": tx_count,
            "backup": backup_path,
        }
    finally:
        connection.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Demo hesabını ve 12 aylık örnek verileri yükler.")
    parser.add_argument(
        "--reset", action="store_true",
        help="demo işletmesinin mevcut kayıtlarını yedek aldıktan sonra silip yeniden yükler",
    )
    args = parser.parse_args(argv)
    try:
        stats = seed_demo_data(DB_PATH, reset=args.reset)
    except (SeedError, BackupError, OSError, sqlite3.Error) as error:
        print(f"Demo verileri yüklenmedi: {error}", file=sys.stderr)
        return 1
    if stats["backup"]:
        print(f"Silmeden önce yedek alındı: {stats['backup']}")
    print(
        f"Demo verileri başarıyla yüklendi ({DB_PATH}):\n"
        f"  - Müşteriler : {stats['customers']}\n"
        f"  - Faturalar  : {stats['invoices']}\n"
        f"  - Tahsilatlar: {stats['payments']}\n"
        f"  - İşlemler   : {stats['transactions']}\n"
        f"Giriş bilgileri -> Kullanıcı adı: {DEMO_USERNAME} | Şifre: {DEMO_PASSWORD}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
