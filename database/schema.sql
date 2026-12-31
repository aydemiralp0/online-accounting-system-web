-- Hesap: küçük işletme gelir-gider ve fatura veritabanı
-- SQLite; para değerleri kayan nokta yerine kuruş cinsinden INTEGER saklanır.
-- AUTOINCREMENT: silinen kaydın id'si yeniden verilmez; eski kalan bir sekme başka bir kaydı değiştiremez.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TRY' CHECK (currency = 'TRY'),
    address TEXT NOT NULL DEFAULT '',
    tax_office TEXT NOT NULL DEFAULT '',
    tax_number TEXT NOT NULL DEFAULT '', -- 10 hane: vergi no, 11 hane: T.C. kimlik no
    invoice_prefix TEXT NOT NULL DEFAULT 'FTR', -- fatura numarasının başı: FTR-2026-001
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    business_id INTEGER REFERENCES businesses(id) ON DELETE SET NULL, -- son açılan işletme; yetki business_members'tadır
    session_key TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))), -- oturum çerezini bu kullanıcıya bağlar
    recovery_code_hash TEXT, -- tek kullanımlık kurtarma kodunun özeti; NULL: kod alınmamış
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Kullanıcının işletmedeki rolü. Yönetici her şeyi, düzenleyici kayıtları değiştirir; viewer yalnızca görür.
CREATE TABLE IF NOT EXISTS business_members (
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (business_id, user_id)
);

-- Tek kullanımlık davet kodları; kod kullanılınca satır silinir.
CREATE TABLE IF NOT EXISTS business_invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
    UNIQUE (business_id, name, type),
    UNIQUE (id, business_id, type)
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0), -- her zaman TL karşılığı; raporlar bunu toplar
    currency TEXT NOT NULL DEFAULT 'TRY' CHECK (currency IN ('TRY', 'USD', 'EUR', 'GBP')),
    foreign_cents INTEGER CHECK (CASE WHEN currency = 'TRY' THEN foreign_cents IS NULL ELSE COALESCE(foreign_cents, 0) > 0 END),
    exchange_rate_e4 INTEGER NOT NULL DEFAULT 10000 CHECK (exchange_rate_e4 > 0), -- on binde bir: 325000 = 32,50 TL
    transaction_date TEXT NOT NULL CHECK (
        length(transaction_date) = 10 AND
        transaction_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
    ),
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (category_id, business_id, type)
        REFERENCES categories(id, business_id, type)
);

CREATE INDEX IF NOT EXISTS idx_business_members_user ON business_members (user_id);
CREATE INDEX IF NOT EXISTS idx_transactions_business_date
    ON transactions (business_id, transaction_date DESC);
CREATE INDEX IF NOT EXISTS idx_transactions_business_type_date
    ON transactions (business_id, type, transaction_date DESC);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    email TEXT,
    phone TEXT,
    address TEXT NOT NULL DEFAULT '',
    tax_office TEXT NOT NULL DEFAULT '',
    tax_number TEXT NOT NULL DEFAULT '', -- 10 hane: vergi no, 11 hane: T.C. kimlik no
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id, business_id)
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    customer_id INTEGER NOT NULL,
    invoice_number TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unpaid'
        CHECK (status IN ('unpaid', 'partially_paid', 'paid', 'cancelled')),
    currency TEXT NOT NULL DEFAULT 'TRY' CHECK (currency IN ('TRY', 'USD', 'EUR', 'GBP')), -- kalem, tahsilat ve iade tutarları da bu birimdedir
    exchange_rate_e4 INTEGER NOT NULL DEFAULT 10000 CHECK (exchange_rate_e4 > 0),
    cancelled_at TEXT, -- NULL: iptal edilmedi veya bu sütundan önce iptal edildi
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (customer_id, business_id)
        REFERENCES customers(id, business_id),
    UNIQUE (business_id, invoice_number),
    UNIQUE (id, business_id)
);

-- İşletmenin o yıl verdiği son fatura sırası. Fatura silinince azalmaz; numara yeniden kullanılmaz.
CREATE TABLE IF NOT EXISTS invoice_counters (
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    last_number INTEGER NOT NULL CHECK (last_number > 0),
    PRIMARY KEY (business_id, year)
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    quantity_milli INTEGER NOT NULL DEFAULT 1000 CHECK (quantity_milli > 0), -- binde bir: 1500 = 1,5
    unit TEXT NOT NULL DEFAULT 'adet' CHECK (unit IN ('adet', 'saat', 'gün', 'ay', 'kg', 'gram', 'litre', 'metre', 'm²', 'paket')),
    unit_amount_cents INTEGER NOT NULL CHECK (unit_amount_cents > 0), -- KDV hariç
    vat_rate INTEGER NOT NULL DEFAULT 0 CHECK (vat_rate IN (0, 1, 10, 20)) -- KDV yüzdesi
);

-- Fatura kesildiği (veya son düzenlendiği) andaki satıcı ve müşteri bilgileri.
-- Satırı olmayan eski faturalar güncel bilgileri gösterir.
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
);

CREATE TABLE IF NOT EXISTS invoice_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    invoice_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    exchange_rate_e4 INTEGER NOT NULL DEFAULT 10000 CHECK (exchange_rate_e4 > 0), -- tahsilat günündeki kur
    payment_date TEXT NOT NULL,
    transaction_id INTEGER UNIQUE REFERENCES transactions(id) ON DELETE SET NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (invoice_id, business_id)
        REFERENCES invoices(id, business_id)
);

-- Müşteriye geri ödenen tahsilat. Fatura borcunu değiştirmez; gider kaydı transaction_id ile bağlıdır.
CREATE TABLE IF NOT EXISTS invoice_refunds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    invoice_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    exchange_rate_e4 INTEGER NOT NULL DEFAULT 10000 CHECK (exchange_rate_e4 > 0), -- iade günündeki kur
    refund_date TEXT NOT NULL,
    transaction_id INTEGER UNIQUE REFERENCES transactions(id) ON DELETE SET NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (invoice_id, business_id)
        REFERENCES invoices(id, business_id)
);

CREATE INDEX IF NOT EXISTS idx_invoices_business_due
    ON invoices (business_id, due_date);
CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice
    ON invoice_items (invoice_id);
CREATE INDEX IF NOT EXISTS idx_invoice_payments_invoice
    ON invoice_payments (invoice_id, payment_date);
CREATE INDEX IF NOT EXISTS idx_invoice_refunds_invoice
    ON invoice_refunds (invoice_id, refund_date);
