# Hesap — Online Accounting System

Küçük işletmelerin gelir ve giderlerini takip etmesi için geliştirilen üniversite ders projesi. Uygulama; kullanıcı hesabı, işlem kayıtları ve mali özetleri tek bir web arayüzünde sunar.

## Özellikler

- Kullanıcı adı ve şifreyle kayıt olma, giriş yapma ve oturumu kapatma.
- Her kullanıcı için ayrı işletme ve işlem verileri.
- Şifrelerin PBKDF2-SHA256 ile hash'lenerek saklanması.
- Gelir ve gider ekleme, düzenleme ve silme.
- İşlem kategorisi, açıklaması, tutarı ve tarihini kaydetme.
- İşlemleri açıklama/kategori, tür ve aya göre arama ve filtreleme.
- Filtrelenmiş kayıtlar üzerinden gelir, gider ve dönem farkı özeti.
- SQLite veritabanında kalıcı kayıt; tutarlar kuruş cinsinden tam sayı olarak saklanır.
- Eski tarayıcı `localStorage` kayıtlarını, ilgili kullanıcının boş veritabanına bir defaya mahsus aktarma.
- Tercihi tarayıcıda hatırlanan açık ve koyu tema.
- Mobil ekranlara uyumlu arayüz.

## Teknolojiler

- **Ön yüz:** HTML, CSS ve JavaScript
- **Sunucu ve API:** Python, Flask
- **Veritabanı:** SQLite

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

Tarayıcıda [http://127.0.0.1:5500](http://127.0.0.1:5500) adresini açın. Uygulamayı `python -m http.server` veya Live Server ile başlatmayın; arayüzün kayıt API'si Flask sunucusu üzerinden çalışır.

Sunucuyu durdurmak için terminalde `Ctrl+C` tuşlarına basın. Sonraki çalıştırmalarda bağımlılıkları yeniden yüklemeden `python server.py` komutu yeterlidir.

## Hesaplar

İlk veritabanı kurulumu bir geliştirme hesabı oluşturur:

- Kullanıcı adı: `user`
- Şifre: `user`

Giriş ekranındaki **Hesap oluştur** seçeneğiyle yeni hesap açılabilir. Kullanıcı adı 3–40 karakter uzunluğunda olmalı ve İngilizce harf, sayı ya da alt çizgi içermelidir. Yeni hesap şifresi en az 8 karakter olmalıdır. Kullanıcı adı veritabanında benzersizdir. Yeni hesap kaydı tamamlanınca kullanıcı otomatik olarak oturum açar.

Geliştirme hesabının kısa şifresini gerçek veya paylaşılan bir ortamda kullanmayın.

## Proje yapısı

```text
web_projesi/
├── database/
│   ├── init_db.py       # SQLite veritabanını ve başlangıç kayıtlarını hazırlar
│   └── schema.sql       # İlişkisel tablo tanımları
├── docs/
│   └── panel-taslagi.md # Özet paneli ve davranış taslağı
├── app.js               # Arayüz davranışı ve API çağrıları
├── index.html           # Gelir-gider ekranı
├── login.html           # Giriş ve kayıt ekranı
├── server.py            # Flask uygulaması ve API uçları
├── styles.css           # Açık/koyu tema ve duyarlı stiller
└── requirements.txt     # Python bağımlılıkları
```

Yerel veritabanı `database/hesap.db` dosyasında oluşturulur; bu dosya Git'e eklenmez.

## API uçları

| Yöntem | Yol | Açıklama |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Yeni kullanıcı hesabı oluşturur |
| `POST` | `/api/auth/login` | Kullanıcı oturumu açar |
| `POST` | `/api/auth/logout` | Kullanıcı oturumunu kapatır |
| `GET` | `/api/transactions` | Oturum açmış kullanıcının işlemlerini listeler |
| `POST` | `/api/transactions` | Gelir veya gider kaydı ekler |
| `PUT` | `/api/transactions/<id>` | İşlem kaydını günceller |
| `DELETE` | `/api/transactions/<id>` | İşlem kaydını siler |

## Proje durumu

Mevcut sürüm kullanıcı kayıt/girişini ve gelir-gider takibini içerir. Fatura/tahsilat ekranları, grafiklerle özet paneli ve Excel/PDF rapor dışa aktarımı proje kapsamındaki sonraki geliştirme adımlarıdır.

Bu uygulama eğitim amaçlı bir prototiptir; resmî muhasebe veya vergi hesabı yerine geçmez.
