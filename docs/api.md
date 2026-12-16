# Hesap — Backend API ve Veri Modeli Dokümantasyonu

Bu belge, **Hesap (Online Accounting System)** uygulamasının Flask tabanlı REST API uç noktalarını, istek/yanıt (JSON) şemalarını ve ilişkisel SQLite veritabanı mimarisini açıklar. Frontend geliştiricileri ekranları ve **Chart.js** grafiklerini bağlarken bu kılavuzu doğrudan referans alabilir.

---

## 1. İlişkisel Veritabanı Şeması (ER Diyagramı)

Tüm parasal değerler kayan nokta yuvarlama hatalarını önlemek için **kuruş cinsinden tam sayı (`INTEGER`)** olarak saklanır (`100,00 TL` = `10000`).

```mermaid
erDiagram
    businesses ||--|| users : "sahiptir"
    businesses ||--o{ categories : "tanımlar"
    businesses ||--o{ transactions : "kaydeder"
    businesses ||--o{ customers : "yönetir"
    businesses ||--o{ invoices : "keser"
    businesses ||--o{ invoice_payments : "tahsil eder"

    categories ||--o{ transactions : "sınıflandırır"
    customers ||--o{ invoices : "alıcıdır"
    invoices ||--|{ invoice_items : "içerir"
    invoices ||--o{ invoice_payments : "ödemesi yapılır"
    transactions ||--o| invoice_payments : "gelir kaydı oluşturur"

    businesses {
        INTEGER id PK
        TEXT name
        TEXT currency "TRY"
        TEXT created_at
    }
    users {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        INTEGER business_id FK
        TEXT created_at
    }
    categories {
        INTEGER id PK
        INTEGER business_id FK
        TEXT name
        TEXT type "income | expense"
    }
    transactions {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER category_id FK
        TEXT type "income | expense"
        INTEGER amount_cents
        TEXT transaction_date "YYYY-MM-DD"
        TEXT description
    }
    customers {
        INTEGER id PK
        INTEGER business_id FK
        TEXT name
        TEXT email
        TEXT phone
        TEXT created_at
    }
    invoices {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER customer_id FK
        TEXT invoice_number
        TEXT issue_date "YYYY-MM-DD"
        TEXT due_date "YYYY-MM-DD"
        TEXT status "unpaid | partially_paid | paid | cancelled"
        INTEGER vat_rate "0 | 1 | 10 | 20 (KDV yüzdesi)"
    }
    invoice_items {
        INTEGER id PK
        INTEGER invoice_id FK
        TEXT description
        INTEGER quantity
        INTEGER unit_amount_cents
    }
    invoice_payments {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER invoice_id FK
        INTEGER amount_cents
        TEXT payment_date "YYYY-MM-DD"
        INTEGER transaction_id FK
    }
```

---

## 2. Genel API Kuralları

- **Temel Adres (Base URL):** `http://127.0.0.1:5500`
- **Veri Biçimi:** İstek ve yanıt gövdeleri `Content-Type: application/json` biçimindedir.
- **Kimlik Doğrulama:** `/api/auth/*` dışındaki tüm uçlar aktif Flask oturumu (`session["business_id"]`) gerektirir. Oturum yoksa `401 Unauthorized` döner:
  ```json
  { "error": "Oturum açmanız gerekiyor." }
  ```
- **Hata Yanıtları:** Doğrulama hatalarında `400 Bad Request`, bulunamayan kayıtlarda `404 Not Found`, çakışmalarda (aynı fatura no veya ilişkili kayıt silme engeli) `409 Conflict` ve `{"error": "Açıklayıcı Türkçe mesaj"}` döner.

---

## 3. Kimlik Doğrulama (`Auth`) Uçları

### `POST /api/auth/register`
Yeni kullanıcı ve işletme hesabı oluşturur, varsayılan gelir/gider kategorilerini tanımlar ve otomatik oturum açar.
- **İstek Gövdesi:**
  ```json
  {
    "username": "atolye_user",
    "password": "guclusifre123"
  }
  ```
- **Başarılı Yanıt (`201 Created`):**
  ```json
  {
    "username": "atolye_user",
    "message": "Kayıt başarılı. Hesabınız açılıyor…"
  }
  ```

### `POST /api/auth/login`
Mevcut kullanıcı ile oturum açar.
- **İstek Gövdesi:** `{"username": "user", "password": "user"}`
- **Başarılı Yanıt (`200 OK`):** `{"username": "user"}`

### `POST /api/auth/logout`
Aktif oturumu sonlandırır.
- **Başarılı Yanıt (`200 OK`):** `{"ok": true}`

### `GET /api/auth/me`
Oturumdaki kullanıcıyı ve **kendi işletmesinin adını** döner (kenar çubuğunda gösterilir). Oturum yoksa `401`.
- **Başarılı Yanıt (`200 OK`):** `{"username": "user", "business_name": "Atölye İşletmem"}`

---

## 4. Gelir ve Gider İşlemleri (`Transactions`)

### `GET /api/transactions`
Giriş yapan işletmenin tüm gelir ve gider kayıtlarını tarih sırasıyla (en yeniden eskiye) listeler.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  [
    {
      "id": 12,
      "type": "income",
      "cents": 1500000,
      "date": "2026-11-05",
      "category": "Hizmet geliri",
      "description": "Web tasarım projesi"
    }
  ]
  ```
Bir fatura tahsilatından otomatik oluşan gelir kayıtlarında ayrıca `"invoice_id": 7` alanı bulunur (kayıt **kilitlidir**, aşağıya bakın).

### `POST /api/transactions`
Yeni gelir veya gider ekler.
- **İstek Gövdesi:**
  ```json
  {
    "type": "expense",
    "cents": 400000,
    "date": "2026-11-08",
    "category": "Kira",
    "description": "Kasım ayı ofis kirası"
  }
  ```
- **Başarılı Yanıt (`201 Created`):** Eklenen işlem nesnesini döner.

### `PUT /api/transactions/<id>`
Belirtilen işlemi günceller. Gövde şeması `POST` ile aynıdır.
Bir fatura tahsilatından oluşan gelir kaydı için `409 Conflict` döner: bu kayıt doğrudan değiştirilemez; tutarlılık için ilgili faturanın tahsilat geçmişi kullanılmalıdır.

### `DELETE /api/transactions/<id>`
İşlemi siler. Başarılı olduğunda `204 No Content` döner.
Fatura tahsilatından oluşan gelir kayıtları için `409 Conflict` döner; tahsilatı geri almak için `DELETE /api/invoices/<id>/payments/<payment_id>` kullanın.

### `POST /api/transactions/import`
Eski sürümde tarayıcının `localStorage` alanında tutulan kayıtları veritabanına tek seferde aktarır. Arayüz bunu, işletmenin hiç işlemi yokken ve tarayıcıda eski kayıt varsa otomatik olarak çağırır; başarılı olursa yerel kayıtları siler.
- **İstek Gövdesi:** `POST /api/transactions` ile aynı şemada nesnelerden oluşan bir JSON dizisi:
  ```json
  [
    { "type": "income", "cents": 50000, "date": "2026-10-01", "category": "Ürün satışı", "description": "Eski kayıt 1" },
    { "type": "expense", "cents": 20000, "date": "2026-10-02", "category": "Ulaşım", "description": "Eski kayıt 2" }
  ]
  ```
- **Başarılı Yanıt (`201 Created`):** `{ "imported": 2 }`
- **Hatalar:**
  - `400 Bad Request`: Gövde bir dizi değilse ya da herhangi bir kayıt geçersizse. İşlem bütündür: tek bir kayıt bile geçersizse hiçbir kayıt eklenmez.
  - `409 Conflict`: İşletmenin veritabanında zaten işlem varsa; mevcut verinin üzerine yazılmaz.

---

## 5. Müşteri Yönetimi (`Customers`)

### `GET /api/customers`
İşletmeye kayıtlı müşterileri alfabetik sırayla listeler.
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?q=aranacak_kelime`: Müşteri adı, e-posta veya telefona göre filtreler.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  [
    {
      "id": 1,
      "name": "Anadolu Teknoloji A.Ş.",
      "email": "iletisim@anadoluteknoloji.com.tr",
      "phone": "0212 555 10 20",
      "created_at": "2026-11-09 15:30:00"
    }
  ]
  ```

### `GET /api/customers/<id>`
Tekil müşteri bilgisini döner (`200 OK` veya `404 Not Found`).

### `POST /api/customers`
Yeni müşteri oluşturur.
- **İstek Gövdesi:**
  ```json
  {
    "name": "Marmara Lojistik Ltd.",
    "email": "muhasebe@marmaralojistik.com",
    "phone": "0216 444 30 40"
  }
  ```
- **Başarılı Yanıt (`201 Created`):** Oluşturulan müşteri nesnesini döner.

### `PUT /api/customers/<id>`
Müşteri bilgilerini günceller (`200 OK`).

### `DELETE /api/customers/<id>`
Müşteriyi siler (`204 No Content`).
> **Not:** Müşteriye ait kesilmiş fatura varsa veri bütünlüğünü korumak için silme engellenir ve `409 Conflict` döner.

---

## 6. Fatura ve Tahsilat Yönetimi (`Invoices & Payments`)

### `GET /api/invoices`
Faturaları özet tutarlarıyla birlikte listeler.
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?status=unpaid` (`unpaid`, `partially_paid`, `paid`, `cancelled` veya `overdue`). `overdue` = ödenmemiş/kısmi ödenmiş ve vadesi geçmiş faturalar. Bilinmeyen değerde `400` döner.
  - `?customer_id=1`
  - `?month=2026-11`
  - `?q=FTR-2026` (Fatura no veya müşteri adı araması)
- **Başarılı Yanıt (`200 OK`):**
  ```json
  [
    {
      "id": 2,
      "customer_id": 1,
      "customer_name": "Anadolu Teknoloji A.Ş.",
      "customer_email": "iletisim@anadoluteknoloji.com.tr",
      "invoice_number": "FTR-2026-002",
      "issue_date": "2026-10-01",
      "due_date": "2026-10-15",
      "status": "partially_paid",
      "subtotal_cents": 5000000,
      "vat_rate": 0,
      "vat_cents": 0,
      "total_cents": 5000000,
      "paid_cents": 2000000,
      "remaining_cents": 3000000,
      "is_overdue": true,
      "created_at": "2026-11-09 15:40:00"
    }
  ]
  ```

### `GET /api/invoices/<id>`
Faturanın kalemlerini (`items`) ve tahsilat geçmişini (`payments`) içeren tam detayını döner.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  {
    "id": 2,
    "customer_id": 1,
    "customer_name": "Anadolu Teknoloji A.Ş.",
    "invoice_number": "FTR-2026-002",
    "issue_date": "2026-10-01",
    "due_date": "2026-10-15",
    "status": "partially_paid",
    "subtotal_cents": 5000000,
    "vat_rate": 0,
    "vat_cents": 0,
    "total_cents": 5000000,
    "paid_cents": 2000000,
    "remaining_cents": 3000000,
    "is_overdue": true,
    "items": [
      {
        "id": 1,
        "description": "Stok ve Depo Takip Modülü",
        "quantity": 1,
        "unit_amount_cents": 3500000,
        "total_cents": 3500000
      },
      {
        "id": 2,
        "description": "El Terminali Entegrasyonu",
        "quantity": 3,
        "unit_amount_cents": 500000,
        "total_cents": 1500000
      }
    ],
    "payments": [
      {
        "id": 1,
        "amount_cents": 2000000,
        "payment_date": "2026-10-10",
        "transaction_id": 84,
        "created_at": "2026-11-09 15:41:00"
      }
    ]
  }
  ```

### `POST /api/invoices`
Müşteriye yeni fatura ve satır kalemleri oluşturur.
- **İstek Gövdesi:**
  ```json
  {
    "customer_id": 1,
    "invoice_number": "FTR-2026-007",
    "issue_date": "2026-11-09",
    "due_date": "2026-11-30",
    "vat_rate": 20,
    "items": [
      {
        "description": "Web Tasarım Hizmeti",
        "quantity": 1,
        "unit_amount_cents": 1500000
      }
    ]
  }
  ```
  - `vat_rate` isteğe bağlıdır (varsayılan `0`); yalnızca `0`, `1`, `10` veya `20` kabul edilir, aksi halde `400`.
  - KDV bir fatura kalemi **değildir**: sunucu `subtotal_cents` (kalemlerin toplamı), `vat_cents` ve `total_cents` (= ara toplam + KDV) alanlarını hesaplar. KDV tam kuruşa **yarım yukarı** yuvarlanır (ör. 1050 kuruşun %1'i = 11).
  - Tahsilat üst sınırı ve panodaki bekleyen alacaklar KDV dahil `total_cents` üzerinden hesaplanır.
- **Başarılı Yanıt (`201 Created`):** Oluşturulan fatura detay nesnesi (ör. `subtotal_cents: 1500000`, `vat_rate: 20`, `vat_cents: 300000`, `total_cents: 1800000`).

### `PUT /api/invoices/<id>`
Henüz tahsilat yapılmamış bir faturayı ve kalemlerini günceller (`200 OK`).

### `POST /api/invoices/<id>/cancel`
Tahsilatı bulunmayan faturayı iptal (`cancelled`) durumuna çeker (`200 OK`).

### `DELETE /api/invoices/<id>`
Tahsilatı bulunmayan faturayı siler (`204 No Content`).

### `POST /api/invoices/<id>/payments`
Faturaya tahsilat ekler. **Otomatik olarak `transactions` tablosuna `income` (gelir) kaydı açar** ve faturanın durumunu (`partially_paid` veya `paid`) günceller.
- **İstek Gövdesi:**
  ```json
  {
    "amount_cents": 1500000,
    "payment_date": "2026-11-09"
  }
  ```
- **Başarılı Yanıt (`201 Created`):**
  ```json
  {
    "payment_id": 5,
    "invoice_id": 7,
    "amount_cents": 1500000,
    "payment_date": "2026-11-09",
    "transaction_id": 89,
    "invoice_status": "paid",
    "message": "Tahsilat kaydedildi ve mali hareketlere gelir olarak işlendi."
  }
  ```

### `DELETE /api/invoices/<id>/payments/<payment_id>`
Hatalı girilen bir tahsilatı geri alır: tahsilat kaydını, onun oluşturduğu **gelir kaydını** siler ve fatura durumunu kalan tahsilatlara göre yeniden hesaplar (`paid` → `partially_paid` / `unpaid`). Başka işletmenin veya olmayan bir tahsilat için `404` döner.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  {
    "invoice_id": 7,
    "invoice_status": "unpaid",
    "message": "Tahsilat silindi; ilgili gelir kaydı da kaldırıldı."
  }
  ```

---

## 7. Özet Paneli ve Chart.js Analitik (`Dashboard`)

### `GET /api/dashboard/summary`
Özet kartlarını, **Chart.js** için 12 aylık gelir/gider/kâr-zarar serisini, kategori bazlı gider dağılımını ve son listeleri tek seferde döner.
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?year=2026&month=11` (Belirtilmezse içinde bulunulan yıl ve ay kullanılır)
- **Başarılı Yanıt (`200 OK`):**
  ```json
  {
    "period": {
      "year": 2026,
      "month": 11,
      "month_name": "Kasım",
      "period_string": "2026-11"
    },
    "cards": {
      "income_cents": 14350000,
      "expense_cents": 5960000,
      "net_cents": 8390000,
      "pending_receivables_cents": 10850000,
      "overdue_receivables_cents": 5500000
    },
    "charts": {
      "monthly_series": [
        {
          "month": "01",
          "month_name": "Ocak",
          "income_cents": 5700000,
          "expense_cents": 4630000,
          "net_cents": 1070000
        }
      ],
      "categories_breakdown": [
        {
          "category": "Personel",
          "cents": 2600000,
          "percentage": 43.6
        },
        {
          "category": "Kira",
          "cents": 2000000,
          "percentage": 33.6
        }
      ]
    },
    "lists": {
      "recent_transactions": [ ... ],
      "pending_invoices": [ ... ]
    }
  }
  ```

---

## 8. Raporlama ve Dışa Aktarma (`Excel CSV & PDF Export`)

| Yöntem | Uç Nokta | Format | Açıklama |
|---|---|---|---|
| `GET` | `/api/reports/transactions/export?type=&month=` | `text/csv` (UTF-8 BOM) | Gelir-gider listesini Microsoft Excel uyumlu `.csv` olarak indirir. |
| `GET` | `/api/reports/invoices/export` | `text/csv` (UTF-8 BOM) | Tüm fatura ve bakiye listesini Excel uyumlu `.csv` olarak indirir. |
| `GET` | `/api/reports/invoices/<id>/pdf` | `application/pdf` | İlgili faturanın A4 boyutunda resmî görünümde PDF belgesini indirir. |
| `GET` | `/api/reports/summary/pdf?year=2026&month=11` | `application/pdf` | Seçilen dönemin mali özet ve kategori gider dağılım raporunu PDF olarak indirir. |
