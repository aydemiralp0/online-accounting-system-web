# Hesap — Online Accounting System

Küçük işletmeler için ders projesi. İlk sürüm, gelir–gider ekranının çalışan yerel prototipidir.

## Çalıştırma

İlk kullanımda proje klasöründe aşağıdaki komutları çalıştırın:

```powershell
python -m pip install -r requirements.txt
python database/init_db.py
python server.py
```

Ardından http://127.0.0.1:5500 adresini açın. Başlangıç hesabı kullanıcı adı `user`, şifre `user` şeklindedir. Giriş ekranından yeni hesap oluşturulabilir. Kullanıcı adları 3–40 karakter ve harf, sayı veya alt çizgiden oluşur; şifre en az 8 karakter olmalıdır. Her hesabın kayıtları ayrı işletme verisinde tutulur. Uygulamayı `python -m http.server` veya Live Server ile açmayın; kayıt API'si Flask sunucusu üzerinden çalışır.

## Mevcut özellikler

- Gelir/gider ekleme, düzenleme ve onayla silme.
- Türe göre kategori seçenekleri; açıklama, tutar ve tarih doğrulama.
- Açıklama/kategori arama, işlem türü ve ay filtresi.
- Filtrelenen kayıtlardan gelir, gider ve dönem farkı hesaplama.
- SQLite veritabanında kalıcılık; tutarlar tam sayı kuruş olarak saklanır.
- Eski sürümün localStorage kayıtları boş veritabanına ilk açılışta bir defa aktarılır.
- Açık/koyu tema seçimi tarayıcıda hatırlanır.
- Mobil uyumlu görünüm, klavye ile kullanılabilen form ve boş durumlar.

Veritabanı `database/hesap.db` dosyasında tutulur ve Git'e eklenmez. Bu yerel ders prototipinde kullanıcı girişi yoktur; fatura, grafik ve rapor dışa aktarımı sonraki aşamalardadır. Gerçek işletme verisi yerine geliştirme verileri kullanın.

## Sonraki aşama

Sonraki aşamalar: gelir-gider özet paneli ve grafikler; müşteri/fatura/tahsilat ekranı; Excel/PDF rapor dışa aktarımı.
