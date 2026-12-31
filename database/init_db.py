"""Create the local SQLite database schema (no accounts or records)."""

import re
import sqlite3
import sys
import hashlib
import secrets
from pathlib import Path


HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from hesap.config import database_path

DB_PATH = database_path()
SCHEMA_PATH = HERE / "schema.sql"

# Herkesin bildiği demo hesabı: yalnızca seed_demo.py oluşturur, HESAP_HTTPS=1 iken giriş yapamaz.
DEMO_USERNAME = "user"
DEMO_PASSWORD = "user"

# Yeni işletmenin ilk kategorileri; kullanıcı sonradan değiştirebilir (hesap/categories.py).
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


def starter_categories(connection: sqlite3.Connection, business_id: int) -> None:
    """Add the starter categories that the business does not have."""
    connection.executemany(
        "INSERT OR IGNORE INTO categories (business_id, name, type) VALUES (?, ?, ?)",
        [(business_id, name, kind) for name, kind in STARTER_CATEGORIES],
    )


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000).hex()
    return f"pbkdf2_sha256$260000${salt}${digest}"


def check_password(password_hash: str, password: str) -> bool:
    try:
        algorithm, rounds, salt, expected = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# En çok altı hane: daha uzun sayı sıra değil, telefon veya tarih gibi başka bir bilgidir.
_SEQUENCE_NUMBER = re.compile(r"-([0-9]{4})-([0-9]{1,6})\Z")
_LEGACY_VAT_ITEM = re.compile(r"^KDV \(%(1|10|20)\)$")


# Kaydı ekleyen ve son değiştiren kullanıcı
AUTHOR_COLUMNS = {
    "transactions": ("created_by", "updated_by"), "customers": ("created_by", "updated_by"),
    "invoices": ("created_by", "updated_by"), "invoice_payments": ("created_by",), "invoice_refunds": ("created_by",),
}


def _add_session_keys(connection: sqlite3.Connection) -> None:
    """Give every user a random key that ties session cookies to that exact user."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    if not columns:
        return
    if "session_key" not in columns:
        # ALTER TABLE rastgele bir varsayılana izin vermez; değerler aşağıda doldurulur.
        connection.execute("ALTER TABLE users ADD COLUMN session_key TEXT NOT NULL DEFAULT ''")
    connection.execute("UPDATE users SET session_key = lower(hex(randomblob(16))) WHERE session_key = ''")


def _add_recovery_codes(connection: sqlite3.Connection) -> None:
    """Add the empty recovery code column; existing users create a code themselves."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    if columns and "recovery_code_hash" not in columns:
        connection.execute("ALTER TABLE users ADD COLUMN recovery_code_hash TEXT")


def _add_invoice_item_index(connection: sqlite3.Connection) -> None:
    """Without this index every invoice total scans the lines of all invoices."""
    if connection.execute("PRAGMA table_info(invoice_items)").fetchone():
        connection.execute("CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice ON invoice_items (invoice_id)")


def _add_billing_details(connection: sqlite3.Connection) -> None:
    """Add empty address and tax fields, and the table with the parties of each new invoice."""
    for table in ("businesses", "customers"):
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for column in ("address", "tax_office", "tax_number"):
            if columns and column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    if connection.execute("PRAGMA table_info(invoices)").fetchone():
        connection.execute("""
            CREATE TABLE IF NOT EXISTS invoice_parties (
                invoice_id INTEGER PRIMARY KEY REFERENCES invoices(id) ON DELETE CASCADE,
                seller_name TEXT NOT NULL,
                seller_address TEXT NOT NULL,
                seller_tax_office TEXT NOT NULL,
                seller_tax_number TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                customer_email TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                customer_address TEXT NOT NULL,
                customer_tax_office TEXT NOT NULL,
                customer_tax_number TEXT NOT NULL
            )
        """)


def _convert_vat_lines(connection: sqlite3.Connection) -> None:
    """Turn the ``KDV (%20)`` line of a version 1 invoice into the rate of its other lines."""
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
        connection.execute("DELETE FROM invoice_items WHERE id = ?", (vat_item[0],))
        connection.execute("UPDATE invoice_items SET vat_rate = ? WHERE invoice_id = ?", (rate, invoice_id))


def _move_vat_rates_to_items(connection: sqlite3.Connection) -> None:
    """Give every invoice line its own VAT rate and drop the rate of the invoice."""
    invoice_columns, item_columns = (
        {row[1] for row in connection.execute(f"PRAGMA table_info({table})")} for table in ("invoices", "invoice_items"))
    if not invoice_columns or not item_columns:
        return
    if "vat_rate" not in item_columns:
        connection.execute(
            "ALTER TABLE invoice_items ADD COLUMN vat_rate INTEGER NOT NULL DEFAULT 0 "
            "CHECK (vat_rate IN (0, 1, 10, 20))"
        )
        if "vat_rate" not in invoice_columns:
            _convert_vat_lines(connection)
    if "vat_rate" in invoice_columns:
        # Yeni veritabanını eski sürüm açarsa sütunu 0 ile geri ekler; 0 bu yüzden kalemlerin oranını ezmez.
        connection.execute(
            "UPDATE invoice_items SET vat_rate = (SELECT i.vat_rate FROM invoices i WHERE i.id = invoice_items.invoice_id) "
            "WHERE invoice_id IN (SELECT i.id FROM invoices i WHERE i.vat_rate != 0)"
        )
        connection.execute("ALTER TABLE invoices DROP COLUMN vat_rate")


def _scale_quantities(connection: sqlite3.Connection) -> None:
    """Store quantities in thousandths, so 1.5 hours fits in an integer, and add the unit of each line."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(invoice_items)")}
    if not columns:
        return
    if "unit" not in columns:
        connection.execute(
            "ALTER TABLE invoice_items ADD COLUMN unit TEXT NOT NULL DEFAULT 'adet' "
            "CHECK (unit IN ('adet', 'saat', 'gün', 'ay', 'kg', 'gram', 'litre', 'metre', 'm²', 'paket'))"
        )
    if "quantity" in columns:
        # Yeni ad, ölçeği bilmeyen eski sürümün 1500 değerini 1500 adet diye okumasını önler.
        connection.execute(
            "ALTER TABLE invoice_items ADD COLUMN quantity_milli INTEGER NOT NULL DEFAULT 1000 CHECK (quantity_milli > 0)"
        )
        connection.execute("UPDATE invoice_items SET quantity_milli = quantity * 1000")
        connection.execute("ALTER TABLE invoice_items DROP COLUMN quantity")


def count_used_numbers(connection: sqlite3.Connection) -> None:
    """Continue every sequence after the invoice numbers that end like ``-2026-012``, whatever their prefix."""
    last_numbers: dict[tuple[int, int], int] = {}
    for business_id, number in connection.execute("SELECT business_id, invoice_number FROM invoices"):
        match = _SEQUENCE_NUMBER.search(number)
        if match and int(match[2]):
            key = business_id, int(match[1])
            last_numbers[key] = max(last_numbers.get(key, 0), int(match[2]))
    connection.executemany(
        "INSERT INTO invoice_counters (business_id, year, last_number) VALUES (?, ?, ?) "
        "ON CONFLICT (business_id, year) DO UPDATE SET last_number = max(last_number, excluded.last_number)",
        [(*key, last) for key, last in last_numbers.items()],
    )


def _add_invoice_counters(connection: sqlite3.Connection) -> None:
    """Add the prefix of the business and the last used invoice number of every year."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(businesses)")}
    if not columns or "invoice_prefix" in columns:
        return
    connection.execute("ALTER TABLE businesses ADD COLUMN invoice_prefix TEXT NOT NULL DEFAULT 'FTR'")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS invoice_counters (
            business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            year INTEGER NOT NULL,
            last_number INTEGER NOT NULL CHECK (last_number > 0),
            PRIMARY KEY (business_id, year)
        )
    """)
    if connection.execute("PRAGMA table_info(invoices)").fetchone():
        count_used_numbers(connection)


def _add_refunds(connection: sqlite3.Connection) -> None:
    """Add the empty refund table and the time of cancellation (unknown for old invoices)."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(invoices)")}
    if not columns:
        return
    if "cancelled_at" not in columns:
        connection.execute("ALTER TABLE invoices ADD COLUMN cancelled_at TEXT")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS invoice_refunds (
            id INTEGER PRIMARY KEY,
            business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            invoice_id INTEGER NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            refund_date TEXT NOT NULL,
            transaction_id INTEGER UNIQUE REFERENCES transactions(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (invoice_id, business_id)
                REFERENCES invoices(id, business_id)
        )
    """)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_invoice_refunds_invoice ON invoice_refunds (invoice_id, refund_date)")


def _add_members(connection: sqlite3.Connection) -> None:
    """Let a business have several users: every existing user becomes the admin of their business."""
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone():
        return
    # SQLite, UNIQUE kısıtını sütundan kaldıramaz; tablo yeniden kurulur. Diğer tablolar users'a bundan sonra bağlanır.
    single_user = any(
        row[2] and [column[2] for column in connection.execute("SELECT * FROM pragma_index_info(?)", (row[1],))] == ["business_id"]
        for row in connection.execute("PRAGMA index_list(users)").fetchall())
    if single_user:
        connection.execute("""
            CREATE TABLE users_new (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                business_id INTEGER REFERENCES businesses(id) ON DELETE SET NULL,
                session_key TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))),
                recovery_code_hash TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            INSERT INTO users_new (id, username, password_hash, business_id, session_key, recovery_code_hash, created_at)
            SELECT id, username, password_hash, business_id, session_key, recovery_code_hash, created_at FROM users
        """)
        connection.execute("DROP TABLE users")
        connection.execute("ALTER TABLE users_new RENAME TO users")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS business_members (
            business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (business_id, user_id)
        )
    """)
    connection.execute("CREATE INDEX IF NOT EXISTS idx_business_members_user ON business_members (user_id)")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS business_invites (
            id INTEGER PRIMARY KEY,
            business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TEXT NOT NULL
        )
    """)
    if single_user:
        connection.execute("INSERT INTO business_members (business_id, user_id, role) SELECT business_id, id, 'admin' FROM users")
    for table, new_columns in AUTHOR_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for column in new_columns:
            if columns and column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER REFERENCES users(id) ON DELETE SET NULL")


# Eski kayıtların hepsi TL'dir: varsayılan değerler doğrudur.
_CURRENCY = "currency TEXT NOT NULL DEFAULT 'TRY' CHECK (currency IN ('TRY', 'USD', 'EUR', 'GBP'))"
_RATE = "exchange_rate_e4 INTEGER NOT NULL DEFAULT 10000 CHECK (exchange_rate_e4 > 0)"
_FOREIGN = ("foreign_cents INTEGER CHECK (CASE WHEN currency = 'TRY' THEN foreign_cents IS NULL "
            "ELSE COALESCE(foreign_cents, 0) > 0 END)")
CURRENCY_COLUMNS = {
    "transactions": (_CURRENCY, _FOREIGN, _RATE), "invoices": (_CURRENCY, _RATE),
    "invoice_payments": (_RATE,), "invoice_refunds": (_RATE,),
}


def _add_currencies(connection: sqlite3.Connection) -> None:
    """Add currency and exchange rate columns; every existing amount is in lira."""
    for table, definitions in CURRENCY_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for definition in definitions:
            if columns and definition.split()[0] not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")


# Uçların id ile adreslediği ve silinebilen kayıtlar. Kullanıcı ve işletme silinmediği için listede yoktur.
AUTOINCREMENT_TABLES = ("business_invites", "categories", "transactions", "customers", "invoices",
                        "invoice_payments", "invoice_refunds")


def _stop_id_reuse(connection: sqlite3.Connection) -> None:
    """Rebuild tables with AUTOINCREMENT, which SQLite cannot add to an existing table.

    Follows https://www.sqlite.org/lang_altertable.html#otheralter. The new table is made from the
    definition in the file, so its columns, their order and every constraint stay as they are.
    """
    outdated = []
    for table in AUTOINCREMENT_TABLES:
        row = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        if row and "INTEGER PRIMARY KEY AUTOINCREMENT" not in row[0]:
            outdated.append((table, row[0]))
    if not outdated:
        return
    if connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        # DROP TABLE, bağlı kayıtları ON DELETE kurallarıyla silerdi (ör. faturanın kalemlerini).
        raise RuntimeError("Şema güncellemesi, yabancı anahtarlar açıkken başlatılmış bir işlemin içinde yapılamaz.")

    def broken_references():
        return sorted(map(repr, connection.execute("PRAGMA foreign_key_check").fetchall()))

    broken = broken_references()
    for table, sql in outdated:
        new_sql, changes = re.subn(
            rf'\ACREATE TABLE "?{table}"?\s*\((\s*)id INTEGER PRIMARY KEY\b',
            rf"CREATE TABLE {table}_new (\1id INTEGER PRIMARY KEY AUTOINCREMENT", sql)
        if not changes:
            raise RuntimeError(f"{table} tablosunun tanımı beklenenden farklı; veritabanı güncellenmedi.")
        extras = connection.execute(
            "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') AND sql IS NOT NULL",
            (table,)).fetchall()
        connection.execute(new_sql)
        connection.execute(f"INSERT INTO {table}_new SELECT * FROM {table}")
        connection.execute(f"DROP TABLE {table}")
        connection.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
        for (extra,) in extras:
            connection.execute(extra)
    # Önceden bozuk olan bağlantı güncellemeyi engellemez; yenisi oluşursa her şey geri alınır.
    if broken_references() != broken:
        raise RuntimeError("Kayıtlar arasındaki bağlantılar korunamadı; veritabanı güncellenmedi.")


def migrate_schema(connection: sqlite3.Connection) -> None:
    """Bring an older database up to date (idempotent).

    Everything happens in one transaction that the caller commits; after an
    error or a crash the file is as it was before.

    Foreign keys are switched off for the rebuild of tables, and SQLite ignores that
    switch inside a transaction. A caller that keeps using the connection turns
    them on again after its commit.

    v13: AUTOINCREMENT ids, so the id of a deleted record is never used again; no record changes.

    v12: currency, exchange rate and foreign amount columns; existing records are in lira.

    v11: ``business_members`` and ``business_invites``; a business can have several
    users. ``created_by`` and ``updated_by`` stay NULL for older records.

    v10: ``invoice_refunds`` and ``invoices.cancelled_at``; no record changes.

    v9: ``businesses.invoice_prefix`` and ``invoice_counters``. Old invoices keep
    their numbers; new ones continue after them.

    v8: ``invoice_items.quantity_milli`` (thousandths) replaces ``quantity``, and
    ``unit`` is added. Old lines become "adet"; no amount changes.

    v7: ``invoice_items.vat_rate`` replaces ``invoices.vat_rate``. Every line
    gets the rate of its invoice, so invoice totals never change.

    v6: address and tax fields of businesses and customers, and ``invoice_parties``.
    Existing invoices get no row there; they keep showing the current details.

    v5: index on ``invoice_items.invoice_id``; no record changes.

    v4: ``users.recovery_code_hash`` (NULL until the user creates a code).

    v3: ``users.session_key`` (see ``_add_session_keys``).

    v2: ``invoices.vat_rate``. Version 1 stored VAT as an invoice line named
    ``KDV (%20)``; those lines are now converted straight to v7, but only when
    the amount matches exactly, so invoice totals never change.
    """
    # Python, ALTER TABLE için kendiliğinden işlem açmaz; açılmazsa her adım ayrı ayrı kalıcı olurdu.
    owns_transaction = not connection.in_transaction
    if owns_transaction:
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
    try:
        _add_session_keys(connection)
        _add_recovery_codes(connection)
        _add_invoice_item_index(connection)
        _add_billing_details(connection)
        _move_vat_rates_to_items(connection)
        _scale_quantities(connection)  # önceki adımlar eski quantity sütununu okur
        _add_invoice_counters(connection)
        _add_refunds(connection)
        _add_members(connection)
        _add_currencies(connection)
        _stop_id_reuse(connection)  # son adım: tabloları bütün sütunlarıyla kopyalar
    except BaseException:
        if owns_transaction:
            connection.rollback()
            connection.execute(f"PRAGMA foreign_keys = {foreign_keys}")
        raise


def initialize(path: Path | None = None) -> None:
    """Create or upgrade the schema; existing accounts and records are kept."""
    path = DB_PATH if path is None else path
    if not path.parent.is_dir():
        # Klasör oluşturulmaz: eksikse kalıcı disk bağlanmamış olabilir.
        raise RuntimeError(f"Veritabanı klasörü bulunamadı: {path.parent}. "
                           "Klasörü oluşturun veya HESAP_DB_PATH değerini düzeltin.")
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        migrate_schema(connection)
        connection.commit()
    finally:
        connection.close()


if __name__ == "__main__":
    initialize()
    print(f"Veritabanı hazır: {DB_PATH}")
