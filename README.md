# Hesap — Online Accounting System

Küçük işletmelerin gelir-gider takibi yapabildiği, fatura kesebildiği ve mali durum özetlerini grafiklerle gördüğü üniversite ders projesi. Uygulama; kullanıcı hesabı, müşteri yönetimi, fatura/tahsilat akışı, **Chart.js** ile çizilen analitik özet grafikleri ve Excel/PDF rapor dışa aktarımını tek bir sistemde sunar.

## Özellikler

- Kullanıcı adı ve şifreyle kayıt olma, giriş yapma ve oturumu kapatma.
- Her kullanıcı için ayrı işletme (`business_id`) ve izole muhasebe verileri.
- Şifrelerin PBKDF2-SHA256 ile hash'lenerek saklanması.
- Gelir ve gider ekleme, düzenleme ve silme; kategorize edilmiş ilişkisel SQLite kaydı.
- Müşteri (`customers`) ekleme, arama, düzenleme ve silme.
- Fatura (`invoices`) ve satır kalemleri (`invoice_items`) oluşturma, vade ve durum (`unpaid`, `partially_paid`, `paid`, `cancelled`) takibi.
- Fatura detay penceresinden fatura düzenleme, iptal etme, silme ve PDF indirme (tahsilat girilmiş faturalar düzenlenemez, iptal edilemez ve silinemez).
- Gelir-gider ve fatura listelerinin başlığındaki **CSV indir** düğmeleri (gelir-gider dışa aktarımı seçili tür ve ay filtresini uygular).
- Fatura tahsilatı (`invoice_payments`) girildiğinde otomatik olarak gelir (`income`) hareketi oluşturma.
- **Chart.js** grafikleri (sütun, çizgi, halka) için 12 aylık gelir/gider/kâr-zarar serisi ve kategori bazlı gider dağılımı analitik API'si. Grafikler açık/koyu temaya göre yeniden renklenir.
- Gelir-gider ve fatura listelerini Microsoft Excel uyumlu CSV (UTF-8 BOM) ve A4 PDF formatında dışa aktarma.
- Sunum ve geliştirme için tek komutla 12 aylık zengin demo verisi yükleme (`database/seed_demo.py`).
- Tercihi tarayıcıda hatırlanan açık ve koyu tema, mobil uyumlu arayüz.

## Teknolojiler

- **Ön yüz:** HTML, CSS, JavaScript, **Chart.js 4.5** (MIT lisanslı yerel kopya: `vendor/chart.umd.js`; internet bağlantısı gerekmez)
- **Sunucu ve API:** Python, Flask, ReportLab (PDF üretimi)
- **Veritabanı:** İlişkisel SQLite (`PRAGMA foreign_keys = ON`, kuruş cinsinden `INTEGER` tutarlar)

## Gereksinimler

- Python 3.10 veya üstü
- `pip`
- Güncel bir web tarayıcısı

## Kurulum ve çalıştırma

PowerShell veya terminalde proje klasörüne gidin ve ilk kullanımda şu komutları çalıştırın:

```powershell
python -m pip install -r requirements.txt
python database/init_db.py
python server.py
```

Sunum veya geliştirme ortamında tüm tabloları ve 12 aylık örnek verileri doldurmak için:

```powershell
python database/seed_demo.py
```

Tarayıcıda [http://127.0.0.1:5500](http://127.0.0.1:5500) adresini açın. Uygulamayı `python -m http.server` veya Live Server ile başlatmayın; arayüzün kayıt API'si Flask sunucusu üzerinden çalışır.

## Yapılandırma ve güvenlik

Sunucu, proje klasöründeki `.env` dosyasını (varsa) açılışta otomatik okur; örnek için `.env.example` dosyasına bakın.

| Değişken | Açıklama |
| --- | --- |
| `HESAP_SECRET_KEY` | Oturum çerezlerini imzalayan gizli anahtar. Üretimde zorunludur. |
| `HESAP_HTTPS` | `1` ise üretim modu: `Secure` çerez, hata ayıklayıcı kapalı ve `HESAP_SECRET_KEY` zorunlu. |

`HESAP_SECRET_KEY` tanımlı değilse (yalnızca geliştirme) sunucu rastgele bir anahtar üretir ve `database/.secret_key` dosyasına kaydeder; böylece sunucu yeniden başladığında oturumlar düşmez. Kodda sabit bir varsayılan anahtar yoktur. Rastgele anahtar üretmek için: `python -c "import secrets; print(secrets.token_hex(32))"`

## Veritabanı güncellemeleri

Açılışta `hesap.db` otomatik olarak güncellenir (`database/init_db.py` içindeki `migrate_schema`). Eski sürümde KDV, `KDV (%20)` adlı ayrı bir fatura kalemi olarak saklanıyordu; bu satırlar yeni `invoices.vat_rate` sütununa dönüştürülür ve fatura toplamları değişmez. Dönüştürme yalnızca tutarı birebir uyuşan satırlarda yapılır.

## Otomatik Testler

Backend API uçlarının ve veritabanı izolasyonunun doğruluğunu test etmek için:

```powershell
python -m unittest discover tests -v
```

## Hesaplar

İlk veritabanı kurulumu ve demo veri scripti bir geliştirme hesabı oluşturur:

- Kullanıcı adı: `user`
- Şifre: `user`

Giriş ekranındaki **Hesap oluştur** seçeneğiyle yeni hesap açılabilir. Kullanıcı adı 3–40 karakter uzunluğunda olmalı ve İngilizce harf, sayı ya da alt çizgi içermelidir. Yeni hesap şifresi en az 8 karakter olmalıdır.

## Proje yapısı

```text
online-accounting-system-web/
├── database/
│   ├── init_db.py           # SQLite veritabanını ve başlangıç kayıtlarını hazırlar
│   ├── seed_demo.py         # Sunum ve test için 12 aylık örnek veri yükleyici
│   └── schema.sql           # İlişkisel tablo tanımları (8 tablo)
├── docs/
│   ├── api.md               # Detaylı REST API referansı ve ER diyagramı
│   └── panel-taslagi.md     # Özet paneli ve davranış taslağı
├── tests/                   # Otomatik birim ve entegrasyon testleri
├── vendor/
│   ├── chart.umd.js         # Chart.js 4.5.1 (yerel kopya, CDN gerekmez)
│   └── LICENSE-chartjs.md   # Chart.js MIT lisansı
├── app.js                   # Arayüz davranışı ve API çağrıları
├── index.html               # Gelir-gider ve muhasebe ekranı
├── login.html               # Giriş ve kayıt ekranı
├── server.py                # Flask uygulaması ve tüm REST API uçları
├── styles.css               # Açık/koyu tema ve duyarlı stiller
└── requirements.txt         # Python bağımlılıkları (Flask, ReportLab)
```

Yerel veritabanı `database/hesap.db` dosyasında oluşturulur; bu dosya Git'e eklenmez.

## API uçları

Detaylı istek/yanıt şemaları ve ER diyagramı için **[`docs/api.md`](docs/api.md)** belgesini inceleyin.

| Yöntem | Yol | Açıklama |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Yeni kullanıcı ve işletme hesabı oluşturur |
| `POST` | `/api/auth/login` | Kullanıcı oturumu açar |
| `POST` | `/api/auth/logout` | Kullanıcı oturumunu kapatır |
| `GET` | `/api/auth/me` | Oturumdaki kullanıcıyı ve işletme adını döner |
| `GET` | `/api/transactions` | Oturum açmış işletmenin işlemlerini listeler |
| `POST` | `/api/transactions` | Gelir veya gider kaydı ekler |
| `PUT` | `/api/transactions/<id>` | İşlem kaydını günceller |
| `DELETE` | `/api/transactions/<id>` | İşlem kaydını siler |
| `POST` | `/api/transactions/import` | Tarayıcıdaki eski (`localStorage`) kayıtları, işletmenin hiç işlemi yoksa tek seferde içe aktarır |
| `GET` | `/api/customers` | Müşterileri listeler ve filtreler (`?q=`) |
| `POST` | `/api/customers` | Yeni müşteri ekler |
| `PUT` | `/api/customers/<id>` | Müşteri bilgilerini günceller |
| `DELETE` | `/api/customers/<id>` | Müşteri kaydını siler |
| `GET` | `/api/invoices` | Faturaları durum (`overdue` dahil), müşteri ve aya göre listeler |
| `GET` | `/api/invoices/<id>` | Fatura detayını, kalemlerini ve tahsilatlarını döner |
| `POST` | `/api/invoices` | Fatura ve satır kalemlerini oluşturur (`vat_rate`: 0, 1, 10 veya 20) |
| `PUT` | `/api/invoices/<id>` | Fatura ve kalemlerini günceller |
| `POST` | `/api/invoices/<id>/cancel` | Faturayı iptal durumuna alır |
| `DELETE` | `/api/invoices/<id>` | Tahsilatsız faturayı siler |
| `POST` | `/api/invoices/<id>/payments` | Faturaya tahsilat ekler ve otomatik gelir kaydı oluşturur |
| `DELETE` | `/api/invoices/<id>/payments/<payment_id>` | Tahsilatı, oluşturduğu gelir kaydını ve fatura durumunu geri alır |
| `GET` | `/api/dashboard/summary` | Chart.js grafikleri ve özet kartları için analitik veri döner |
| `GET` | `/api/reports/transactions/export` | İşlemleri Excel uyumlu CSV olarak indirir |
| `GET` | `/api/reports/invoices/export` | Faturaları Excel uyumlu CSV olarak indirir |
| `GET` | `/api/reports/invoices/<id>/pdf` | Faturayı A4 PDF belgesi olarak indirir |
| `GET` | `/api/reports/summary/pdf` | Dönemsel mali özet raporunu PDF olarak indirir |

Bu uygulama eğitim amaçlı bir üniversite ders projesidir; resmî muhasebe veya vergi beyanı yerine geçmez.
