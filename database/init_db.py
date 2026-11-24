"""Create the local SQLite database and starter business/category records."""

import re
import sqlite3
import hashlib
import secrets
from pathlib import Path


HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "hesap.db"
SCHEMA_PATH = HERE / "schema.sql"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000).hex()
    return f"pbkdf2_sha256$260000${salt}${digest}"


_LEGACY_VAT_ITEM = re.compile(r"^KDV \(%(1|10|20)\)$")


def migrate_schema(connection: sqlite3.Connection) -> None:
    """Bring an older database up to date (idempotent).

    v2: ``invoices.vat_rate``. Earlier versions stored VAT as an invoice line
    named ``KDV (%20)``; those lines are converted to the new column, but only
    when the amount matches exactly, so invoice totals never change.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(invoices)")}
    if not columns or "vat_rate" in columns:
        return
    connection.execute(
        "ALTER TABLE invoices ADD COLUMN vat_rate INTEGER NOT NULL DEFAULT 0 "
        "CHECK (vat_rate IN (0, 1, 10, 20))"
    )
    candidates = connection.execute(
        "SELECT DISTINCT invoice_id FROM invoice_items WHERE description LIKE 'KDV (%)'"
    ).fetchall()
    for (invoice_id,) in candidates:
        items = connection.execute(
            "SELECT id, description, quantity, unit_amount_cents FROM invoice_items "
            "WHERE invoice_id = ? ORDER BY id",
            (invoice_id,),
        ).fetchall()
        vat_items = [it for it in items if _LEGACY_VAT_ITEM.match(it[1]) and it[2] == 1]
        if len(vat_items) != 1:
            continue
        vat_item = vat_items[0]
        rate = int(_LEGACY_VAT_ITEM.match(vat_item[1]).group(1))
        subtotal = sum(it[2] * it[3] for it in items if it[0] != vat_item[0])
        if subtotal <= 0 or (subtotal * rate + 50) // 100 != vat_item[3]:
            continue
        connection.execute("UPDATE invoices SET vat_rate = ? WHERE id = ?", (rate, invoice_id))
        connection.execute("DELETE FROM invoice_items WHERE id = ?", (vat_item[0],))


def initialize() -> None:
    connection = sqlite3.connect(DB_PATH)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        migrate_schema(connection)
        connection.execute(
            "INSERT INTO businesses (name) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM businesses)",
            ("Atölye İşletmem",),
        )
        business_id = connection.execute(
            "SELECT id FROM businesses ORDER BY id LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
            ("user", hash_password("user"), business_id),
        )
        starter_categories = [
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
        connection.executemany(
            "INSERT OR IGNORE INTO categories (business_id, name, type) VALUES (?, ?, ?)",
            [(business_id, name, kind) for name, kind in starter_categories],
        )
        connection.commit()
    finally:
        connection.close()
    print(f"Veritabanı hazır: {DB_PATH}")


if __name__ == "__main__":
    initialize()
