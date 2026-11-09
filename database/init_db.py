"""Create the local SQLite database and starter business/category records."""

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


def initialize() -> None:
    connection = sqlite3.connect(DB_PATH)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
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
