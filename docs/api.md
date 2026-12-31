# Hesap — Backend API ve Veri Modeli Dokümantasyonu

Bu belge, **Hesap (Online Accounting System)** uygulamasının Flask tabanlı REST API uç noktalarını, istek/yanıt (JSON) şemalarını ve ilişkisel SQLite veritabanı mimarisini açıklar. Frontend geliştiricileri ekranları ve **Chart.js** grafiklerini bağlarken bu kılavuzu doğrudan referans alabilir.

---

## 1. İlişkisel Veritabanı Şeması (ER Diyagramı)

Tüm parasal değerler kayan nokta yuvarlama hatalarını önlemek için **kuruş cinsinden tam sayı (`INTEGER`)** olarak saklanır (`100,00 TL` = `10000`).

```mermaid
erDiagram
    businesses ||--|{ business_members : "üyeleri"
    users ||--o{ business_members : "üyelikleri"
    businesses ||--o{ business_invites : "davet eder"
    businesses ||--o{ categories : "tanımlar"
    businesses ||--o{ transactions : "kaydeder"
    businesses ||--o{ customers : "yönetir"
    businesses ||--o{ invoices : "keser"
    businesses ||--o{ invoice_payments : "tahsil eder"

    categories ||--o{ transactions : "sınıflandırır"
    customers ||--o{ invoices : "alıcıdır"
    invoices ||--|{ invoice_items : "içerir"
    invoices ||--o{ invoice_payments : "ödemesi yapılır"
    invoices ||--o| invoice_parties : "kesildiği günkü bilgiler"
    transactions ||--o| invoice_payments : "gelir kaydı oluşturur"

    businesses {
        INTEGER id PK
        TEXT name
        TEXT currency "TRY"
        TEXT address
        TEXT tax_office
        TEXT tax_number "10 veya 11 hane"
        TEXT invoice_prefix "FTR"
        TEXT created_at
    }
    invoice_counters {
        INTEGER business_id PK, FK
        INTEGER year PK
        INTEGER last_number "o yıl verilen son sıra"
    }
    users {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        INTEGER business_id FK "son açılan işletme, NULL olabilir"
        TEXT session_key
        TEXT recovery_code_hash "NULL olabilir"
        TEXT created_at
    }
    business_members {
        INTEGER business_id PK, FK
        INTEGER user_id PK, FK
        TEXT role "admin | editor | viewer"
        TEXT created_at
    }
    business_invites {
        INTEGER id PK
        INTEGER business_id FK
        TEXT code_hash UK
        TEXT role
        INTEGER created_by FK
        TEXT created_at
        TEXT expires_at "7 gün sonra"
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
        INTEGER amount_cents "her zaman TL karşılığı"
        TEXT currency "TRY | USD | EUR | GBP"
        INTEGER foreign_cents "TL kayıtta NULL"
        INTEGER exchange_rate_e4 "on binde bir: 325000 = 32,50 TL"
        TEXT transaction_date "YYYY-MM-DD"
        TEXT description
        INTEGER created_by FK
        INTEGER updated_by FK
    }
    customers {
        INTEGER id PK
        INTEGER business_id FK
        TEXT name
        TEXT email
        TEXT phone
        TEXT address
        TEXT tax_office
        TEXT tax_number "10 veya 11 hane"
        TEXT created_at
        INTEGER created_by FK
        INTEGER updated_by FK
    }
    invoices {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER customer_id FK
        TEXT invoice_number
        TEXT issue_date "YYYY-MM-DD"
        TEXT due_date "YYYY-MM-DD"
        TEXT status "unpaid | partially_paid | paid | cancelled"
        TEXT currency "TRY | USD | EUR | GBP"
        INTEGER exchange_rate_e4 "on binde bir: 325000 = 32,50 TL"
        TEXT cancelled_at "NULL olabilir"
        INTEGER created_by FK
        INTEGER updated_by FK
    }
    invoice_refunds {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER invoice_id FK
        INTEGER amount_cents "faturanın para biriminde"
        INTEGER exchange_rate_e4 "on binde bir: 325000 = 32,50 TL"
        TEXT refund_date "YYYY-MM-DD"
        INTEGER transaction_id FK "gider kaydı"
        INTEGER created_by FK
        TEXT created_at
    }
    invoice_items {
        INTEGER id PK
        INTEGER invoice_id FK
        TEXT description
        INTEGER quantity_milli "binde bir: 1500 = 1,5"
        TEXT unit "adet | saat | gün | ay | kg | gram | litre | metre | m² | paket"
        INTEGER unit_amount_cents "KDV hariç"
        INTEGER vat_rate "0 | 1 | 10 | 20 (KDV yüzdesi)"
    }
    invoice_parties {
        INTEGER invoice_id PK, FK
        TEXT seller_name
        TEXT seller_address
        TEXT seller_tax_office
        TEXT seller_tax_number
        TEXT customer_name
        TEXT customer_email
        TEXT customer_phone
        TEXT customer_address
        TEXT customer_tax_office
        TEXT customer_tax_number
    }
    invoice_payments {
        INTEGER id PK
        INTEGER business_id FK
        INTEGER invoice_id FK
        INTEGER amount_cents "faturanın para biriminde"
        INTEGER exchange_rate_e4 "on binde bir: 325000 = 32,50 TL"
        TEXT payment_date "YYYY-MM-DD"
        INTEGER transaction_id FK
        INTEGER created_by FK
    }
```

---

## 2. Genel API Kuralları

- **Temel Adres (Base URL):** `http://127.0.0.1:5500`
- **Veri Biçimi:** İstek ve yanıt gövdeleri `Content-Type: application/json` biçimindedir.
- **Para Birimi ve Kur:** İşlem ve faturalar `TRY`, `USD`, `EUR` veya `GBP` olabilir. Kuru kullanıcı girer; uygulama hiçbir dış servisten kur almaz.
  - `exchange_rate_e4`, 1 birimin TL karşılığının on binde bir ölçeğindeki tam sayı halidir: `325000` = 32,50 TL. Dövizde zorunludur (`1`–`100000000`); TL'de gönderilmez veya `10000` olur.
  - TL karşılığı = tutar × kur, tam kuruşa **yarım yukarı** yuvarlanır. 1 kuruşun altında kalan veya üst sınırı aşan karşılık `400` döner.
  - Raporlar, pano ve grafikler yalnızca TL karşılıklarını toplar. Bekleyen alacak, kalan bakiyenin **fatura kuruyla** karşılığıdır; tahsilat ve iade **kendi kurlarıyla** gelir ve gider olur. Aradaki kur farkı için ayrıca kayıt oluşturulmaz.
  - `currency` verilmezse kayıt TL'dir. Döviz cinsinden bir kayıt `currency` olmadan güncellenmek istenirse `400` döner; böylece önbellekte kalmış eski bir arayüz dövizi TL'ye çeviremez.
- **Kimlik Doğrulama:** `register`, `login`, `recover` ve `logout` dışındaki tüm uçlar aktif Flask oturumu gerektirir. Çerezdeki kullanıcı, işletme üyeliği ve oturum anahtarı her istekte veritabanıyla karşılaştırılır. Oturum yoksa veya eşleşme bozulmuşsa (ör. kullanıcı işletmeden çıkarılmışsa veya şifre başka bir oturumdan değiştirilmiş ya da kurtarma koduyla yenilenmişse) oturum temizlenir ve `401 Unauthorized` döner:
  ```json
  { "error": "Oturum açmanız gerekiyor." }
  ```
- **Roller:** Kullanıcının açık işletmedeki rolü her istekte veritabanından okunur; rol değişikliği açık oturuma hemen uygulanır.

  | Rol | Yetki |
  |---|---|
  | `viewer` (salt okunur) | Bütün `GET` uçları ve indirmeler. Kayıt değiştiren uçlar `403` ve `Bu işletmede yalnızca görüntüleme yetkiniz var.` döner. |
  | `editor` (düzenleyici) | Ek olarak işlem, kategori, müşteri, fatura, tahsilat, iade ve CSV aktarma. |
  | `admin` (yönetici) | Ek olarak işletme bilgilerini değiştirme, üye ve davet yönetimi. Diğer roller bu uçlarda `403` ve `Bu işlem için yönetici yetkisi gerekir.` alır. |

  Kendi hesabıyla ilgili uçlar (`/api/auth/*`, `/api/businesses/*`, `DELETE /api/members/me`) her role açıktır.
- **Açık İşletme (`X-Business-Id`, isteğe bağlı başlık):** Oturum çerezi bütün sekmelerde ortaktır. İstemci, gösterdiği işletmenin numarasını bu başlıkla gönderirse ve oturumda artık başka bir işletme açıksa istek `409` ile reddedilir; eski sekme yanlış işletmeye kayıt yazamaz.
- **Ekleyen ve Değiştiren:** İşlem, müşteri ve fatura nesnelerinde `created_by` ve `updated_by`, tahsilat ve iadelerde `created_by` kullanıcı adını verir. Bu özellikten önceki kayıtlarda ve hiç değiştirilmemiş kayıtların `updated_by` alanında değer `null` olur.
- **Hata Yanıtları:** Doğrulama hatalarında `400 Bad Request`, bulunamayan kayıtlarda `404 Not Found`, çakışmalarda (aynı fatura no veya ilişkili kayıt silme engeli) `409 Conflict` ve `{"error": "Açıklayıcı Türkçe mesaj"}` döner. Veritabanı başka bir yazma işlemi nedeniyle kilitliyse de `409` döner; istek kısa süre sonra tekrarlanabilir. JSON nesnesi bekleyen uçlar başka türde (dizi, metin, sayı) veya bozuk gövdeye `400` döner. `/api/*` altındaki `404`, `405`, `413` ve `500` yanıtları da aynı JSON biçimindedir.
- **Gövde Boyutu:** İstek gövdesi en fazla 30.100.000 bayt, `/api/auth/*` uçlarında 16.384 bayt olabilir. Daha büyük gövde okunmadan `413 Content Too Large` ve `{"error": "Gönderilen veri çok büyük."}` döner; giriş denemesi sayılmaz. `Content-Length` içermeyen (chunked) gövdenin okunması sınırda kesilir ve aynı yanıt döner.
- **Geçersiz Karakterler:** JSON gövdesindeki herhangi bir metin (iç içe alanlar ve alan adları dahil) eşi olmayan bir vekil karakter (`"\ud800"`) veya `\u0000` içeriyorsa istek `400` ile reddedilir ve hiçbir şey kaydedilmez. Emoji ve geçerli vekil çiftleri (`"\ud83d\ude00"`) kabul edilir. `/api/auth/*` uçları bu karakterleri kendi kurallarıyla yanıtlar: girişte bilinmeyen kullanıcıyla aynı `401`, kurtarmada hatalı kodla aynı `403`. Arama metnindeki (`q`) çözülemeyen baytlar (`%FF`) ve `%00` hata vermez, hiçbir kayıtla eşleşmez.
- **Tarihler:** Gecikme (`is_overdue`, `overdue`) ve varsayılan dönem hesapları sunucunun saat diliminden bağımsız olarak Türkiye tarihine (`Europe/Istanbul`) göre yapılır. `created_at` alanları UTC'dir (`YYYY-MM-DD HH:MM:SS`); istemci gösterirken yerel saate çevirmelidir.

### Sayfalama
`GET /api/transactions`, `GET /api/customers` ve `GET /api/invoices` sayfa sayfa alınabilir:
- `?limit=50`: Sayfadaki kayıt sayısı, 1–200 (varsayılan `50`).
- `?page=1`: Sayfa numarası, 1'den başlar (varsayılan `1`).

İkisinden biri verilirse yanıt aşağıdaki nesnedir; ikisi de verilmezse bütün kayıtlar düz dizi olarak döner. `total`, filtrelere uyan bütün kayıtların sayısıdır.
```json
{ "items": [ ... ], "total": 137, "page": 1, "limit": 50 }
```
Son sayfadan büyük `page` hata değildir: `items` boş, `total` doğru döner. Boş değer dahil geçersiz `limit` veya `page` `400` alır. Sıralama kesindir (eşitlikte `id`): kayıtlar değişmedikçe hiçbir kayıt iki sayfada görünmez veya atlanmaz.

---

### `GET /healthz`
Sağlık kontrolü; oturum gerektirmez. Uygulama çalışıyor ve veritabanı okunabiliyorsa `200 OK` ile `{ "status": "ok" }`, veritabanına ulaşılamıyorsa `503 Service Unavailable` ile `{ "error": "Veritabanına ulaşılamıyor." }` döner.

---

## 3. Kimlik Doğrulama (`Auth`) Uçları

### `POST /api/auth/register`
Yeni kullanıcı oluşturur ve otomatik oturum açar. `invite_code` verilmezse (veya boşsa) kullanıcı için varsayılan kategorileri olan yeni bir işletme açılır ve kullanıcı onun yöneticisi olur. Geçerli bir [davet kodu](#davet-kodu) verilirse yeni işletme açılmaz, kullanıcı davet edildiği işletmeye katılır; kod geçersizse `400` döner ve hesap açılmaz. Yanıttaki `recovery_code` yalnızca bir kez gösterilir (aşağıdaki **Kurtarma Kodu** bölümüne bakın).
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
    "recovery_code": "7K3M-Q9XT-04BD-WZ5H",
    "message": "Kayıt başarılı. Hesabınız açılıyor…"
  }
  ```
- **Şifre Kuralı:** 8–128 karakter; uymayan şifre `400` alır. Aynı kural şifre değiştirmede ve hesap kurtarmada da geçerlidir.

### `POST /api/auth/login`
Mevcut kullanıcı ile oturum açar ve en son açılan işletmesini açar. Kullanıcının hiç işletmesi kalmamışsa (tek üyeliğinden çıkarılmışsa) boş bir işletme oluşturulur.
- **İstek Gövdesi:** `{"username": "user", "password": "user"}`
- **Başarılı Yanıt (`200 OK`):** `{"username": "user"}`
- **Demo Hesabı (`403 Forbidden`):** `HESAP_HTTPS=1` iken varsayılan demo şifresiyle giriş engellenir.
- **Çok Fazla Hatalı Deneme (`429 Too Many Requests`):** `Retry-After` başlığıyla döner.

### `POST /api/auth/password`
Oturumdaki kullanıcının şifresini değiştirir. İsteği yapan oturum açık kalır; kullanıcının diğer bütün oturumları kapanır ve sonraki isteklerinde `401` alır. Gövde yalnızca `Content-Type: application/json` ile kabul edilir.
- **İstek Gövdesi:** `{"current_password": "eskisifre123", "new_password": "yenisifre456"}`
- **Başarılı Yanıt (`200 OK`):** `{"message": "Şifreniz değiştirildi. Diğer cihazlardaki oturumlar kapatıldı."}`
- **Geçersiz İstek (`400 Bad Request`):** Gövde JSON nesnesi değilse, alanlardan biri eksikse veya metin değilse, yeni şifre kayıttaki şifre kuralına uymuyorsa ya da mevcut şifreyle aynıysa.
- **Oturum Yok (`401 Unauthorized`):** `{"error": "Oturum açmanız gerekiyor."}`
- **Mevcut Şifre Hatalı (`403 Forbidden`):** `{"error": "Mevcut şifre hatalı."}`. Hiçbir şey değişmez. Aynı anda gelen iki değiştirme isteğinden yalnızca biri başarılı olur, diğeri de bu yanıtı alır.
- **Çok Fazla Hatalı Deneme (`429 Too Many Requests`):** `Retry-After` başlığıyla döner. Hesap başına dakikada 10 hatalı mevcut şifre denemesine izin verilir; istek hangi adresten veya oturumdan gelirse gelsin aynı sayaç kullanılır. Sayaç `POST /api/auth/recovery-code` ile ortaktır. Diğer yanıtlar sayılmaz.

Şifre değiştirmek kurtarma kodunu geçersiz kılmaz.

### Kurtarma Kodu
Şifresini unutan kullanıcının hesabına dönmesini sağlayan tek kullanımlık koddur. Biçimi `XXXX-XXXX-XXXX-XXXX` şeklindedir (80 bit rastgele; I, L, O ve U harfleri kullanılmaz). Girişte büyük/küçük harf, boşluk ve tire önemsizdir; `O` sıfır, `I` ve `L` bir sayılır. Sunucu kodun yalnızca özetini saklar, bu yüzden kod sonradan yeniden gösterilemez. Kod içeren yanıtlar `Cache-Control: no-store` başlığıyla gönderilir. Kodu kaybolan veya hiç alınmamış bir hesap, şifresi de unutulmuşsa bu yolla kurtarılamaz.

### `POST /api/auth/recovery-code`
Oturumdaki kullanıcıya yeni bir kurtarma kodu oluşturur; varsa eski kod geçersiz olur.
- **İstek Gövdesi:** `{"current_password": "eskisifre123"}`
- **Başarılı Yanıt (`200 OK`):** `{"recovery_code": "7K3M-Q9XT-04BD-WZ5H", "message": "Yeni kurtarma kodunuz oluşturuldu. Eski kod artık geçersiz."}`. Hesabın daha önce kodu yoksa mesaj `Kurtarma kodunuz oluşturuldu.` olur.
- **Geçersiz İstek (`400 Bad Request`):** Gövde JSON nesnesi değilse veya `current_password` eksikse ya da metin değilse.
- **Oturum Yok (`401 Unauthorized`):** `{"error": "Oturum açmanız gerekiyor."}`
- **Mevcut Şifre Hatalı (`403 Forbidden`):** `{"error": "Mevcut şifre hatalı."}`. Eski kod geçerli kalır.
- **Çakışma (`409 Conflict`):** Kod aynı anda başka bir istekle yenilendiyse döner; diğer isteğin döndürdüğü kod geçerlidir.
- **Çok Fazla Hatalı Deneme (`429 Too Many Requests`):** Şifre değiştirmeyle ortak sayaç: hesap başına dakikada toplam 10 hatalı mevcut şifre.

### `POST /api/auth/recover`
Kurtarma koduyla yeni şifre belirler; oturum gerekmez. İsteği yapan tarayıcıda oturum açılır, kullanıcının önceki bütün oturumları kapanır ve kullanılan kodun yerine yeni bir kod verilir.
- **İstek Gövdesi:** `{"username": "atolye_user", "recovery_code": "7K3M-Q9XT-04BD-WZ5H", "new_password": "yenisifre456"}`
- **Başarılı Yanıt (`200 OK`):** `{"username": "atolye_user", "recovery_code": "<yeni kod>", "message": "Şifreniz yenilendi. Yeni kurtarma kodunuzu saklayın."}`
- **Geçersiz İstek (`400 Bad Request`):** Gövde JSON nesnesi değilse, alanlardan biri eksikse veya metin değilse ya da yeni şifre kurala uymuyorsa. Kullanıcı aranmadan önce denetlenir.
- **Hatalı Bilgi (`403 Forbidden`):** `{"error": "Kullanıcı adı veya kurtarma kodu hatalı."}`. Kullanıcı yoksa, kodu yoksa, kod yanlışsa veya daha önce kullanılmışsa yanıt aynıdır.
- **Demo Hesabı (`403 Forbidden`):** `HESAP_HTTPS=1` iken şifresi hâlâ varsayılan demo şifresi olan hesap kurtarma koduyla da açılamaz.
- **Çok Fazla Hatalı Deneme (`429 Too Many Requests`):** `Retry-After` başlığıyla döner. Girişteki gibi bir adresten aynı kullanıcı adına dakikada 10, bütün kullanıcı adlarına toplam 50 hatalı denemeye izin verilir; yalnızca `403` yanıtları sayılır.

### `POST /api/auth/logout`
Aktif oturumu sonlandırır.
- **Başarılı Yanıt (`200 OK`):** `{"ok": true}`

### `GET /api/auth/me`
Oturumdaki kullanıcıyı, açık işletmeyi, kullanıcının oradaki rolünü, bütün işletmelerini ve kurtarma kodu olup olmadığını döner. Oturum yoksa `401`.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  {
    "username": "user",
    "business_id": 1,
    "business_name": "Atölye İşletmem",
    "role": "admin",
    "is_shared": false,
    "businesses": [{ "id": 1, "name": "Atölye İşletmem", "role": "admin" }],
    "has_recovery_code": false
  }
  ```
  `is_shared`, işletmenin başka üyesi veya başkasının eklediği ya da değiştirdiği bir kaydı varsa `true` olur; arayüz ekleyen bilgisini yalnızca o zaman gösterir.

---

## 4. İşletme Bilgileri (`Business`)

### `GET /api/business`
Oturumdaki işletmenin faturalarda görünen bilgilerini döner. Girilmemiş alanlar `""` olur.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  {
    "name": "Örnek Atölye Ltd.",
    "address": "Deneme Sokak No: 1\nKadıköy / İstanbul",
    "tax_office": "Kadıköy",
    "tax_number": "1234567890",
    "invoice_prefix": "FTR"
  }
  ```

### `PUT /api/business`
İşletme bilgilerini değiştirir; yalnızca yönetici. Gövde ve yanıt (`200 OK`) `GET` ile aynı biçimdedir. Verilmeyen veya `null` olan isteğe bağlı alan boşaltılır. Daha önce kesilmiş faturalardaki [satıcı bilgisi](#faturadaki-taraf-bilgileri) değişmez.
- `name` zorunludur: 1–100 karakter, tek satır.
- `address`, `tax_office` ve `tax_number` aşağıdaki kurallara uyar.
- `invoice_prefix` yeni [fatura numaralarının](#fatura-numarası) başıdır: 1–10 harf veya rakam. Verilmezse kayıtlı ön ek kalır.
- **Geçersiz İstek (`400 Bad Request`):** Kurallardan birine uyulmazsa hiçbir alan değişmez.

### Üyeler

Bir kullanıcı birden çok işletmeye, bir işletme birden çok kullanıcıya bağlı olabilir. Oturumda her zaman tek bir işletme açıktır ve bütün veri uçları onunla sınırlıdır. Her işletmede en az bir yönetici kalır: son yöneticiyi çıkarma, ayrılması veya rolünün düşürülmesi `409` alır.

- **`GET /api/members`** (her rol): `[{"user_id": 1, "username": "user", "role": "admin", "created_at": "2026-11-09 15:30:00", "is_self": true}]`
- **`PUT /api/members/<user_id>`** (yönetici): `{"role": "editor"}` ile rolü değiştirir. Bilinmeyen rol `400`, üye olmayan kullanıcı `404` alır.
- **`DELETE /api/members/<user_id>`** (yönetici): Üyeyi çıkarır. Oturumları bir sonraki istekte `401` alır; eklediği kayıtlar kalır.
- **`DELETE /api/members/me`** (her rol): Açık işletmeden ayrılır; kullanıcının başka bir işletmesi, yoksa boş yeni bir işletme açılır.

### Davet Kodu
Kurtarma koduyla aynı biçimdedir (`XXXX-XXXX-XXXX-XXXX`, 80 bit). Bir kez kullanılır, 7 gün geçerlidir ve yalnızca özeti saklanır; bu yüzden sonradan yeniden gösterilemez. Kodu oluşturan yönetici işletmeden çıkarılır, ayrılır veya yöneticilikten düşürülürse o işletme için oluşturduğu kullanılmamış kodlar silinir; diğer yöneticilerin kodları geçerli kalır.

- **`POST /api/invites`** (yönetici): `{"role": "viewer"}` ile kod oluşturur. Yanıt (`201 Created`): `{"id": 3, "code": "7K3M-Q9XT-04BD-WZ5H", "role": "viewer", "created_at": "…", "expires_at": "…"}`
- **`GET /api/invites`** (yönetici): Kullanılmamış ve süresi dolmamış davetler (`id`, `role`, `created_at`, `expires_at`, `created_by`); kodun kendisi dönmez.
- **`DELETE /api/invites/<id>`** (yönetici): Daveti iptal eder.
- **`POST /api/businesses/join`** (oturum açmış kullanıcı): `{"code": "7K3M-Q9XT-04BD-WZ5H"}` ile işletmeye katılır ve onu açar. Yanıt: `{"business_id": 2, "business_name": "…", "message": "…"}`. Geçersiz, kullanılmış veya süresi dolmuş kod `400` alır. Kullanıcı zaten üyeyse `409` döner ve kod harcanmaz.
- **`POST /api/businesses/switch`**: `{"business_id": 1}` ile kullanıcının başka bir işletmesini açar; üye olmadığı işletme `404` alır. Seçim, sonraki girişlerde de geçerlidir.

### Adres ve Vergi Bilgisi Kuralları
İşletme ve müşteride aynıdır; üç alan da isteğe bağlı metindir. Baştaki ve sondaki boşluklar silinir.

| Alan | Kural |
|---|---|
| `address` | En çok 300 karakter ve 5 satır. `\r\n`, `\n` olarak saklanır; başka kontrol karakteri kabul edilmez. |
| `tax_office` | En çok 60 karakter, tek satır. |
| `tax_number` | Boşluklar atılır; yalnızca 0–9 rakamlarından oluşan 10 (vergi no) veya 11 (T.C. kimlik no) hane. Numaranın gerçekliği denetlenmez. |

---

## 5. Gelir ve Gider İşlemleri (`Transactions`)

### `GET /api/transactions`
Giriş yapan işletmenin tüm gelir ve gider kayıtlarını tarih sırasıyla (en yeniden eskiye) listeler. [Sayfalanabilir](#sayfalama).
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?q=kira`: Açıklama veya kategoride arar; kurallar müşteri aramasıyla aynıdır.
  - `?type=income` (`income` veya `expense`). Bilinmeyen değerde `400` döner.
  - `?category_id=4`: Yalnızca bu kategorinin kayıtları. Sayı değilse `400` döner; işletmede böyle bir kategori yoksa sonuç boştur.
  - `?month=2026-11`: İşlem tarihinin ayı. `YYYY-AA` biçiminde geçerli bir ay değilse `400` döner.
  - `?date_from=2026-11-01` ve `?date_to=2026-11-30`: Tarih aralığı; iki uç da dahildir, tek başına da kullanılabilir. Geçersiz tarihte `400` döner.
- Birden çok parametre verilirse hepsini sağlayan kayıtlar döner; boş parametre yok sayılır. `GET /api/reports/transactions/export` aynı parametreleri aynı kurallarla uygular.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  [
    {
      "id": 12,
      "type": "income",
      "cents": 1500000,
      "currency": "TRY",
      "foreign_cents": null,
      "exchange_rate_e4": 10000,
      "date": "2026-11-05",
      "category": "Hizmet geliri",
      "description": "Web tasarım projesi",
      "created_by": "user",
      "updated_by": null
    }
  ]
  ```
`cents` her zaman TL karşılığıdır. Döviz kaydında `foreign_cents` kendi birimindeki tutardır ([para birimi ve kur](#2-genel-api-kuralları)).

Bir fatura tahsilatından oluşan gelir ve iadesinden oluşan gider kayıtlarında ayrıca `"invoice_id": 7` alanı bulunur (kayıt **kilitlidir**, aşağıya bakın).

### `POST /api/transactions`
Yeni gelir veya gider ekler. `category`, işletmenin o türdeki kategorilerinden birinin tam adıdır; yoksa `400` döner.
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
- **Döviz:** `cents` yerine tutar ve kur gönderilir; `cents` değerini sunucu hesaplar (burada `326625`):
  ```json
  {
    "type": "expense",
    "currency": "USD",
    "foreign_cents": 10050,
    "exchange_rate_e4": 325000,
    "date": "2026-11-08",
    "category": "Kira",
    "description": "Sunucu kirası"
  }
  ```
- **Başarılı Yanıt (`201 Created`):** Eklenen işlem nesnesini döner.

### `PUT /api/transactions/<id>`
Belirtilen işlemi günceller. Gövde şeması `POST` ile aynıdır.
Bir fatura tahsilatından veya iadesinden oluşan kayıt için `409 Conflict` döner: bu kayıt doğrudan değiştirilemez; tutarlılık için ilgili faturanın tahsilat ve iade geçmişi kullanılmalıdır.

### `DELETE /api/transactions/<id>`
İşlemi siler. Başarılı olduğunda `204 No Content` döner.
Fatura tahsilatından veya iadesinden oluşan kayıtlar için `409 Conflict` döner; geri almak için `DELETE /api/invoices/<id>/payments/<payment_id>` veya `DELETE /api/invoices/<id>/refunds/<refund_id>` kullanın.

### `POST /api/transactions/import`
Eski sürümde tarayıcının `localStorage` alanında tutulan kayıtları veritabanına tek seferde aktarır. Arayüz bunu, işletmenin hiç işlemi yokken ve tarayıcıda eski kayıt varsa, kayıt sayısını gösterip kullanıcının onayını aldıktan sonra çağırır; başarılı olursa yerel kayıtları siler. Onay verilmezse kayıtlar tarayıcıda kalır.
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
  - `409 Conflict`: İşletmenin veritabanında zaten işlem varsa; mevcut verinin üzerine yazılmaz. Aynı anda gelen içe aktarma isteklerinden yalnızca biri kabul edilir.

### `POST /api/imports/transactions/preview` ve `POST /api/imports/customers/preview`
CSV metnini okur, her satırı denetler ve sonucu döner; hiçbir kayıt eklemez.
- **İstek Gövdesi:** `{ "csv": "Tarih;İşlem Türü;Kategori;Açıklama;Tutar (TL)\n31.01.2026;Gelir;Hizmet geliri;Satış;1.234,50" }`
- **Dosya:** İlk dolu satır başlıktır; sütun sırası serbesttir, tanınmayan sütunlar yok sayılır. Ayırıcı `;`, `,` veya sekme olabilir. En fazla 5.000 kayıt ve 5.000.000 karakter.
  - İşlem: `Tarih` (`2026-01-31` veya `31.01.2026`), `İşlem Türü` (`Gelir` / `Gider`), `Kategori` (işletmede tanımlı olmalı), `Açıklama`, `Tutar (TL)` (`1.234,50` veya `1234.50`). Döviz satırı için ayrıca `Para Birimi`, `Kur` (`32,5`) ve `Tutar (Döviz)` gerekir; bu satırda `Tutar (TL)` okunmaz, kurdan hesaplanır. `GET /api/reports/transactions/export` dosyası doğrudan kullanılabilir.
  - Müşteri: `Ad Soyad / Ünvan` (zorunlu), `E-posta`, `Telefon`, `Adres`, `Vergi Dairesi`, `Vergi No`.
- **Başarılı Yanıt (`200 OK`):** `record`, kaydetme ucuna gönderilecek nesnedir; hatalı satırda `null` olur ve `error` nedenini yazar.
  ```json
  {
    "rows": [
      {
        "line": 2,
        "record": { "type": "income", "date": "2026-01-31", "category": "Hizmet geliri", "description": "Satış", "cents": 123450 },
        "error": null,
        "duplicate": false
      }
    ]
  }
  ```
- `duplicate`, kaydın olası tekrar olduğunu gösterir: işlemde aynı tarih, tür, tutar ve açıklama; müşteride aynı ad, e-posta veya vergi numarası, kayıtlarda ya da dosyanın önceki satırlarında vardır.
- **Hata (`400 Bad Request`):** Dosya boş, çok büyük veya bozuksa ya da zorunlu bir sütun yoksa.

### `POST /api/imports/transactions` ve `POST /api/imports/customers`
Seçilen kayıtları tek işlemde ekler. Olası tekrarlar burada engellenmez; seçim kullanıcınındır.
- **İstek Gövdesi:** `{ "records": [ ... ] }`; öğeler `POST /api/transactions` veya `POST /api/customers` gövdesiyle aynı şemadadır (1–5.000 kayıt).
- **Başarılı Yanıt (`201 Created`):** `{ "imported": 2 }`
- **Hata (`400 Bad Request`):** Tek bir kayıt bile geçersizse hiçbiri eklenmez; ileti kaydın sırasını içerir (`2. kayıt: ...`).

---

## 6. Kategoriler (`Categories`)

Her işletmenin kendi gelir ve gider kategorileri vardır; kayıt sırasında başlangıç kategorileri oluşturulur. İşlemler kategoriye `id` ile bağlıdır: ad değişince eski kayıtlarda, grafiklerde, CSV ve PDF'te yeni ad görünür.

### `GET /api/categories`
Kategorileri önce gelir, sonra gider olmak üzere, tür içinde oluşturulma sırasıyla döner. Sayfalanmaz.
- **Sorgu Parametresi (İsteğe Bağlı):** `?type=income` (`income` veya `expense`). Bilinmeyen değerde `400` döner.
- **Başarılı Yanıt (`200 OK`):** `transaction_count`, kategorideki işlem sayısıdır (tahsilattan oluşan gelirler dahil).
  ```json
  [
    { "id": 1, "name": "Hizmet geliri", "type": "income", "transaction_count": 12 },
    { "id": 4, "name": "Kira", "type": "expense", "transaction_count": 0 }
  ]
  ```

### `POST /api/categories`
Yeni kategori ekler.
- **İstek Gövdesi:** `{"name": "Danışmanlık", "type": "income"}`
- **Başarılı Yanıt (`201 Created`):** Oluşturulan kategori nesnesi.
- **Geçersiz İstek (`400 Bad Request`):** `type` geçersizse veya ad kurala uymuyorsa. Ad, baştaki ve sondaki boşluklar silindikten sonra 1–40 karakter olmalıdır; satır sonu ve kontrol karakteri içeremez.
- **Aynı Ad (`409 Conflict`):** İşletmede aynı türde bu adlı bir kategori varsa. Büyük/küçük harf ayrımı Türkçe harflerde de yok sayılır (`ı` ve `i` eş sayılır). Gelir ve giderde aynı ad kullanılabilir.

### `PUT /api/categories/<id>`
Kategorinin adını değiştirir. Ad kuralları ve hatalar `POST` ile aynıdır; kategorinin kendi adının yalnızca harf büyüklüğü de değiştirilebilir.
- **İstek Gövdesi:** `{"name": "Ofis kirası"}`. Tür değiştirilemez; `type` gönderilir ve mevcut türden farklıysa `400` döner.
- **Başarılı Yanıt (`200 OK`):** Güncel kategori nesnesi.
- **Bulunamadı (`404 Not Found`):** Kategori yoksa veya başka işletmeninse.

### `DELETE /api/categories/<id>`
Kategoriyi siler. İçinde kayıt varsa kayıtlar önce `move_to` kategorisine taşınır; taşıma ve silme tek işlemdir. Tahsilattan oluşan gelir kayıtları da taşınır; tutarlar ve tahsilat bağları değişmez.
- **Sorgu Parametresi:** `?move_to=2`: Kayıtların taşınacağı kategori. Kategoride kayıt yoksa gerekmez.
- **Başarılı Yanıt (`200 OK`):** `{"moved": 12}` (taşınan kayıt sayısı).
- **Geçersiz Hedef (`400 Bad Request`):** `move_to` verilmişse işletmenin aynı türdeki başka bir kategorisi olmalıdır.
- **Bulunamadı (`404 Not Found`):** Kategori yoksa veya başka işletmeninse.
- **Çakışma (`409 Conflict`):** Türün son kategorisi silinemez. Kategoride kayıt varken `move_to` verilmezse yanıtta kayıt sayısı da bulunur:
  ```json
  { "error": "Bu kategoride 12 kayıt var. Silmek için kayıtların taşınacağı kategoriyi seçin.", "transaction_count": 12 }
  ```

---

## 7. Müşteri Yönetimi (`Customers`)

### `GET /api/customers`
İşletmeye kayıtlı müşterileri alfabetik sırayla listeler. [Sayfalanabilir](#sayfalama).
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?q=aranacak_kelime`: Müşteri adı, e-posta veya telefona göre filtreler. Büyük/küçük harf ayrımı Türkçe harflerde de yok sayılır (`şirin`, `ŞİRİN` kaydını bulur; `ı` ve `i` eş sayılır); `%` ve `_` düz karakter olarak aranır.
- **Başarılı Yanıt (`200 OK`):**
  ```json
  [
    {
      "id": 1,
      "name": "Anadolu Teknoloji A.Ş.",
      "email": "iletisim@anadoluteknoloji.com.tr",
      "phone": "0212 555 10 20",
      "address": "Örnek Mahallesi Deneme Sokak No: 1\nÇankaya / Ankara",
      "tax_office": "Örnek",
      "tax_number": "1111111111",
      "created_at": "2026-11-09 15:30:00"
    }
  ]
  ```

### `GET /api/customers/options`
Seçim kutuları için işletmenin bütün müşterilerini, listeyle aynı sırada ve yalnızca `id` ile `name` alanlarıyla döner. Sayfalanmaz.
- **Başarılı Yanıt (`200 OK`):** `[{"id": 1, "name": "Anadolu Teknoloji A.Ş."}]`

### `GET /api/customers/<id>`
Tekil müşteri bilgisini döner (`200 OK` veya `404 Not Found`).

### `POST /api/customers`
Yeni müşteri oluşturur. `email` isteğe bağlıdır; verilirse `ad@alan.uzantı` biçiminde ve boşluksuz olmalıdır, aksi halde `400` döner. `address`, `tax_office` ve `tax_number` için [işletmeyle aynı kurallar](#adres-ve-vergi-bilgisi-kuralları) geçerlidir.
- **İstek Gövdesi:**
  ```json
  {
    "name": "Marmara Lojistik Ltd.",
    "email": "muhasebe@marmaralojistik.com",
    "phone": "0216 444 30 40",
    "address": "Örnek Mahallesi Deneme Sokak No: 2\nTuzla / İstanbul",
    "tax_office": "Örnek",
    "tax_number": "2222222222"
  }
  ```
- **Başarılı Yanıt (`201 Created`):** Oluşturulan müşteri nesnesini döner.

### `PUT /api/customers/<id>`
Müşteri bilgilerini günceller (`200 OK`). Gövde `POST` ile aynıdır; verilmeyen isteğe bağlı alan boşaltılır. Daha önce kesilmiş faturalardaki [müşteri bilgisi](#faturadaki-taraf-bilgileri) değişmez.

### `DELETE /api/customers/<id>`
Müşteriyi siler (`204 No Content`).
> **Not:** Müşteriye ait kesilmiş fatura varsa veri bütünlüğünü korumak için silme engellenir ve `409 Conflict` döner.

---

## 8. Fatura ve Tahsilat Yönetimi (`Invoices & Payments`)

### `GET /api/invoices`
Faturaları özet tutarlarıyla birlikte, düzenleme tarihine göre en yeniden eskiye listeler. [Sayfalanabilir](#sayfalama).
- **Sorgu Parametreleri (İsteğe Bağlı):**
  - `?status=unpaid` (`unpaid`, `partially_paid`, `paid`, `cancelled`, `overdue` veya `open`). `open` = ödenmemiş ve kısmi ödenmiş faturalar (paneldeki bekleyen tahsilat). `overdue` = ödenmemiş/kısmi ödenmiş ve vadesi geçmiş faturalar. Bilinmeyen değerde `400` döner.
  - `?customer_id=1`: Yalnızca bu müşterinin faturaları. Sayı değilse `400` döner; işletmede böyle bir müşteri yoksa sonuç boştur.
  - `?month=2026-11`: Düzenleme tarihinin ayı. `YYYY-AA` biçiminde geçerli bir ay değilse `400` döner.
  - `?issued_from=2026-11-01` ve `?issued_to=2026-11-30`: Düzenleme tarihi aralığı; kurallar vade aralığıyla aynıdır.
  - `?due_from=2026-11-01` ve `?due_to=2026-11-30`: Vade tarihi aralığı; iki uç da dahildir, tek başına da kullanılabilir. `YYYY-AA-GG` biçiminde geçerli bir tarih değilse `400` döner. Başlangıç bitişten sonraysa sonuç boştur.
  - `?q=FTR-2026` (Fatura no veya müşteri adı araması; kurallar müşteri aramasıyla aynıdır)
- Birden çok parametre verilirse hepsini sağlayan faturalar döner; boş parametre yok sayılır. `GET /api/reports/invoices/export` aynı parametreleri aynı kurallarla uygular.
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
      "currency": "TRY",
      "exchange_rate_e4": 10000,
      "subtotal_cents": 5000000,
      "vat_cents": 850000,
      "total_cents": 5850000,
      "paid_cents": 2000000,
      "refunded_cents": 0,
      "remaining_cents": 3850000,
      "total_try_cents": 5850000,
      "remaining_try_cents": 3850000,
      "is_overdue": true,
      "created_at": "2026-11-09 15:40:00",
      "cancelled_at": null
    }
  ]
  ```

### `GET /api/invoices/<id>`
Faturanın kalemlerini (`items`), [KDV dökümünü](#fatura-tutarları-ve-kdv) (`vat_breakdown`), tahsilat (`payments`) ve iade (`refunds`: `id`, `amount_cents`, `exchange_rate_e4`, `refund_date`, `transaction_id`, `created_at`, `created_by`) geçmişini ve [taraf bilgilerini](#faturadaki-taraf-bilgileri) (`seller`, `customer`) içeren tam detayını döner.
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
    "currency": "TRY",
    "exchange_rate_e4": 10000,
    "subtotal_cents": 5000000,
    "vat_cents": 850000,
    "total_cents": 5850000,
    "paid_cents": 2000000,
    "refunded_cents": 0,
    "remaining_cents": 3850000,
    "total_try_cents": 5850000,
    "remaining_try_cents": 3850000,
    "is_overdue": true,
    "cancelled_at": null,
    "items": [
      {
        "id": 1,
        "description": "Stok ve Depo Takip Modülü",
        "quantity_milli": 1000,
        "unit": "adet",
        "unit_amount_cents": 3500000,
        "vat_rate": 20,
        "total_cents": 3500000
      },
      {
        "id": 2,
        "description": "El Terminali Entegrasyonu",
        "quantity_milli": 3000,
        "unit": "adet",
        "unit_amount_cents": 500000,
        "vat_rate": 10,
        "total_cents": 1500000
      }
    ],
    "vat_breakdown": [
      { "vat_rate": 10, "subtotal_cents": 1500000, "vat_cents": 150000 },
      { "vat_rate": 20, "subtotal_cents": 3500000, "vat_cents": 700000 }
    ],
    "payments": [
      {
        "id": 1,
        "amount_cents": 2000000,
        "exchange_rate_e4": 10000,
        "payment_date": "2026-10-10",
        "transaction_id": 84,
        "created_at": "2026-11-09 15:41:00"
      }
    ],
    "refunds": [],
    "seller": {
      "name": "Örnek Atölye Ltd.",
      "address": "Deneme Sokak No: 1\nKadıköy / İstanbul",
      "tax_office": "Kadıköy",
      "tax_number": "1234567890"
    },
    "customer": {
      "name": "Anadolu Teknoloji A.Ş.",
      "email": "iletisim@anadoluteknoloji.com.tr",
      "phone": "0212 555 10 20",
      "address": "Örnek Mahallesi Deneme Sokak No: 1\nÇankaya / Ankara",
      "tax_office": "Örnek",
      "tax_number": "1111111111"
    }
  }
  ```

#### Fatura Tutarları ve KDV
KDV oranı kaleme aittir; bir faturada farklı oranlar bulunabilir. Kalem, KDV, toplam, tahsilat ve iade tutarları faturanın para birimindedir; yalnızca `*_try_cents` alanları fatura kuruyla TL karşılığıdır. Tutarları sunucu hesaplar:
- `items[].total_cents`: Kalemin **KDV hariç** tutarı (miktar × birim fiyat). Her kalem ayrı ayrı tam kuruşa **yarım yukarı** yuvarlanır: 1,5 × 3,33 TL = 4,995 → 5,00 TL.
- `subtotal_cents`: Kalemlerin KDV hariç toplamı. `total_cents` = `subtotal_cents` + `vat_cents`.
- `vat_cents`: Aynı orandaki kalemlerin tutarları toplanır ve KDV her oran için **bir kez**, tam kuruşa **yarım yukarı** yuvarlanarak hesaplanır; sonuç bu tutarların toplamıdır. Örneğin 1050 kuruşun %1'i 11 kuruştur; %20'lik 2 kuruşluk üç kalemin KDV'si 1 kuruştur (6 × %20 = 1,2).
- `vat_breakdown`: Oranların ayrı ayrı KDV hariç tutarı ve KDV'si. Orana göre artan sıradadır, yalnızca faturada bulunan oranları (`0` dahil) içerir ve toplamı `subtotal_cents` ile `vat_cents` değerlerini verir. Yalnızca fatura detayında (oluşturma ve güncelleme yanıtları dahil) vardır, listede yoktur.

Tahsilat üst sınırı, fatura durumu ve panodaki bekleyen alacaklar KDV dahil `total_cents` üzerinden hesaplanır.

#### Fatura Numarası
Numarayı sunucu verir ve sonradan değişmez: `ön ek-yıl-sıra`, ör. `FTR-2026-001`.
- Sıra her işletmede ve düzenleme tarihinin (`issue_date`) her yılında 1'den başlar, birer birer artar. Aynı anda gelen istekler de farklı ve ardışık numara alır; başarısız istek sırayı ilerletmez.
- Silinen faturanın numarası yeniden kullanılmaz; silinen fatura bu yüzden sırada boşluk olarak görünür.
- Ön ek [işletme ayarından](#put-apibusiness) gelir. Değişince sıra baştan başlamaz, eski numaralar değişmez.
- Fatura düzenlenirken düzenleme yılı değişse de numara aynı kalır.
- Bu özellikten önce elle yazılmış numaralar korunur. `-2026-012` gibi bitenler o yılın sırasına sayılır ve yeni numaralar onlardan sonra gelir.

#### Faturadaki Taraf Bilgileri
Her fatura, kesildiği andaki işletme (`seller`) ve müşteri (`customer`) bilgilerini saklar. İşletme veya müşteri sonradan değişse de faturanın bu alanları ve PDF'i aynı kalır; fatura düzenlenirse (`PUT`) bilgiler o anki haliyle yenilenir. Bu özellikten önce kesilmiş ve o zamandan beri düzenlenmemiş faturalarda saklanan bilgi yoktur; onlar güncel bilgileri gösterir. Boş alanlar `""` olur.

`customer_name` ve `customer_email` ile fatura listesi, arama ve CSV müşterinin **güncel** bilgisini kullanır.

### `POST /api/invoices`
Müşteriye yeni fatura ve satır kalemleri oluşturur.
- **İstek Gövdesi:**
  ```json
  {
    "customer_id": 1,
    "issue_date": "2026-11-09",
    "due_date": "2026-11-30",
    "items": [
      {
        "description": "Web Tasarım Hizmeti",
        "quantity_milli": 1000,
        "unit": "adet",
        "unit_amount_cents": 1500000,
        "vat_rate": 20
      },
      {
        "description": "Kullanım Kitabı",
        "quantity_milli": 2000,
        "unit": "adet",
        "unit_amount_cents": 50000,
        "vat_rate": 10
      }
    ]
  }
  ```
  - `currency` ve `exchange_rate_e4` isteğe bağlıdır; verilmezse fatura TL'dir. Örneğin `"currency": "USD", "exchange_rate_e4": 325000`. Ayrıntılar: [para birimi ve kur](#2-genel-api-kuralları).
  - `invoice_number` gönderilemez (`400`); [numarayı sunucu verir](#fatura-numarası).
  - `quantity_milli` miktarın binde bir ölçeğindeki tam sayı halidir: `1500` = 1,5; `1` = 0,001. En çok `100000000` (100.000) olabilir; verilmezse `1000` (1) kabul edilir. Ondalıklı sayı ve metin `400` döner.
  - `unit` şunlardan biridir: `adet`, `saat`, `gün`, `ay`, `kg`, `gram`, `litre`, `metre`, `m²`, `paket`. Verilmezse `adet` kabul edilir.
  - Yuvarlanmış tutarı 1 kuruşun altında kalan kalem `400` döner.
  - Kalemdeki eski `quantity` alanı kaldırıldı; gönderilirse `400` döner. Böylece önbellekte kalmış eski bir arayüz yanlış miktarlı fatura kaydedemez.
  - `vat_rate` her kalemde **zorunludur**; yalnızca `0`, `1`, `10` veya `20` tam sayıları kabul edilir. Eksik veya geçersizse `400` döner.
  - Faturanın üst düzeyindeki eski `vat_rate` alanı kaldırıldı. Gönderilirse değeri ne olursa olsun `400` döner; böylece önbellekte kalmış eski bir arayüz yanlış KDV'li fatura kaydedemez.
  - KDV ayrı bir fatura kalemi olarak gönderilmez; [tutarları sunucu hesaplar](#fatura-tutarları-ve-kdv).
- **Başarılı Yanıt (`201 Created`):** Oluşturulan fatura detay nesnesi (ör. `subtotal_cents: 1600000`, `vat_cents: 310000`, `total_cents: 1910000`).

### `PUT /api/invoices/<id>`
Henüz tahsilat yapılmamış bir faturayı ve kalemlerini günceller (`200 OK`). Gövde `POST` ile aynıdır; kalemlerin tamamı gönderilenlerle değiştirilir. Faturada saklanan [taraf bilgileri](#faturadaki-taraf-bilgileri) de yenilenir.

### `POST /api/invoices/<id>/cancel`
Faturayı iptal eder (`cancelled`, `200 OK`) ve zamanı `cancelled_at` alanına yazar. Tahsilat geçmişi silinmez.
- Faturada iade edilmemiş tahsilat varsa gövdede bu tutar onaylanır; tutar aynı işlemde bugünün tarihiyle [iade edilir](#post-apiinvoicesidrefunds):
  ```json
  { "refund_cents": 12000 }
  ```
- Döviz faturasında iade varsa bugünkü kur da (`exchange_rate_e4`) zorunludur.
- Gövde yoksa `refund_cents` `0` sayılır; tahsilatı olmayan fatura gövdesiz iptal edilebilir.
- **Çakışma (`409 Conflict`):** Onaylanan tutar güncel tutardan farklıysa hiçbir şey değişmez. Yanıttaki `refund_cents` onaylanması gereken tutardır.

### `DELETE /api/invoices/<id>`
Tahsilatı bulunmayan faturayı siler (`204 No Content`).

### `POST /api/invoices/<id>/payments`
Faturaya tahsilat ekler. **Otomatik olarak `transactions` tablosuna `income` (gelir) kaydı açar** ve faturanın durumunu (`partially_paid` veya `paid`) günceller.
- **İstek Gövdesi:**
  ```json
  {
    "amount_cents": 1500000,
    "payment_date": "2026-11-09",
    "category_id": 1
  }
  ```
  - `amount_cents` faturanın para birimindedir. Döviz faturasında tahsilat gününün kuru (`exchange_rate_e4`) zorunludur; gelir kaydı bu kurla TL'ye çevrilir.
  - `category_id` isteğe bağlıdır: gelir kaydının yazılacağı kategori. İşletmenin gelir kategorisi değilse `400` döner. Verilmezse `Hizmet geliri`, o yoksa en eski gelir kategorisi kullanılır; işletmenin hiç gelir kategorisi yoksa `400` döner.
- **Başarılı Yanıt (`201 Created`):**
  ```json
  {
    "payment_id": 5,
    "invoice_id": 7,
    "amount_cents": 1500000,
    "exchange_rate_e4": 10000,
    "try_cents": 1500000,
    "payment_date": "2026-11-09",
    "transaction_id": 89,
    "invoice_status": "paid",
    "message": "Tahsilat kaydedildi ve mali hareketlere gelir olarak işlendi."
  }
  ```

Kalan bakiyeyi aşan veya `payment_date` değeri bugünden (Türkiye tarihi) ileri ya da faturanın `issue_date` tarihinden önce olan tahsilat `400` döner. Fatura düzenleme, iptal, silme ve tahsilat istekleri veritabanında sırayla işlenir; aynı anda gelen tahsilatların toplamı fatura tutarını aşamaz.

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
Tahsilatın iade edilmiş kısmı kalan tahsilatla karşılanmıyorsa `409` döner; önce iade silinir.

### `POST /api/invoices/<id>/refunds`
Tahsil edilen paranın tamamını veya bir kısmını iade eder. İade, tarihinde "İadeler" kategorisinde `expense` (gider) kaydı olur; kategori yoksa eklenir. Tahsilatlar, fatura durumu ve kalan borç değişmez. İptal edilmiş faturaya da iade eklenebilir.
- **İstek Gövdesi:**
  ```json
  { "amount_cents": 5000, "refund_date": "2026-11-12" }
  ```
  - Döviz faturasında iade gününün kuru (`exchange_rate_e4`) zorunludur; gider kaydı bu kurla TL'ye çevrilir.
  - Tutar, tahsil edilen ile daha önce iade edilenin farkını aşamaz.
  - Tarih ilk tahsilattan önce veya bugünden ileri olamaz.
- **Başarılı Yanıt (`201 Created`):** `refund_id`, `invoice_id`, `amount_cents`, `exchange_rate_e4`, `try_cents`, `refund_date`, `transaction_id`, `message`.

### `DELETE /api/invoices/<id>/refunds/<refund_id>`
Hatalı girilen iadeyi ve gider kaydını birlikte siler (`200 OK`).

---

## 9. Özet Paneli ve Chart.js Analitik (`Dashboard`)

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
      "pending_receivables_cents": 13345000,
      "overdue_receivables_cents": 6850000
    },
    "charts": {
      "monthly_series": [
        {
          "year": 2026,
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
Bütün tutarlar TL'dir. Tek istisna `pending_invoices[].remaining_cents`: faturanın kendi para birimindedir ve birim `currency` alanındadır.

---

## 10. Raporlama ve Dışa Aktarma (`Excel CSV & PDF Export`)

| Yöntem | Uç Nokta | Format | Açıklama |
|---|---|---|---|
| `GET` | `/api/reports/transactions/export?q=&type=&category_id=&month=&date_from=&date_to=` | `text/csv` (UTF-8 BOM) | Gelir-gider listesini Microsoft Excel uyumlu `.csv` olarak indirir. Filtreler, sıralama ve `400` hataları `GET /api/transactions` ile aynıdır; parametresiz çağrı bütün işlemleri verir. |
| `GET` | `/api/reports/invoices/export?q=&customer_id=&status=&month=&issued_from=&issued_to=&due_from=&due_to=` | `text/csv` (UTF-8 BOM) | Fatura ve bakiye listesini Excel uyumlu `.csv` olarak indirir. Parametreler, sıralama ve `400` hataları `GET /api/invoices` ile aynıdır; parametresiz çağrı bütün faturaları verir. |
| `GET` | `/api/reports/invoices/<id>/pdf` | `application/pdf` | İlgili faturanın A4 boyutunda resmî görünümde PDF belgesini indirir. İşletme ve müşteri bilgileri `GET /api/invoices/<id>` yanıtındaki `seller` ve `customer` ile aynıdır; boş alanlar yazılmaz. Kalemlerin KDV oranı ayrı sütundadır; toplamlarda `0` dışındaki her oran için bir KDV satırı bulunur. `Content-Disposition` hem ASCII adı (`filename`) hem asıl adı (`filename*`, UTF-8) içerir. |
| `GET` | `/api/reports/summary?date_from=2026-10-01&date_to=2026-11-15` | JSON | Dönemin özeti: `GET /api/dashboard/summary` yanıtındaki `cards`, `charts` ve `lists`; `period` ise `date_from`, `date_to`, `title` ve `transaction_count` içerir. |
| `GET` | `/api/reports/summary/pdf?date_from=2026-10-01&date_to=2026-11-15` | `application/pdf` | Aynı özeti güncel işletme adıyla PDF olarak indirir. Dönem `?year=2026&month=11` ile de verilebilir. |

Özet dönemi en fazla 24 ay olabilir; `date_from` ve `date_to` birlikte verilir, geçersiz dönemde `400` döner. `monthly_series` dönemin aylarını içerir; dönem tek bir tam aysa karşılaştırma için o yılın 12 ayı döner.

CSV dosyalarında `=`, `+`, `-`, `@` veya denetim karakteriyle başlayan kullanıcı metinlerinin (açıklama, kategori, müşteri adı, fatura no) başına `'` eklenir; böylece Excel bunları formül olarak çalıştırmaz. Tutar sütunları sayı olarak kalır.

`(TL)` sütunları TL karşılığıdır (faturalarda fatura kuruyla). `Para Birimi`, `Kur` ve `(Döviz)` sütunları sondadır; TL kayıtlarda `Kur` ve `(Döviz)` boştur. Fatura PDF'i faturanın para birimindedir; döviz faturasında kur ve genel toplamın TL karşılığı da yazılır.
