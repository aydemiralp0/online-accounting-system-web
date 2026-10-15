# Hesap — Online Accounting System

Küçük işletmeler için ders projesi. İlk sürüm, gelir–gider ekranının çalışan yerel prototipidir.

## Çalıştırma

Proje klasöründe `python -m http.server 5500 --bind 127.0.0.1` komutunu çalıştırın, ardından http://127.0.0.1:5500 adresini açın. Alternatif olarak VS Code Live Server kullanılabilir. Bu sürüm için paket kurulumu veya derleme gerekmez.

## Mevcut özellikler

- Gelir/gider ekleme, düzenleme ve onayla silme.
- Türe göre kategori seçenekleri; açıklama, tutar ve tarih doğrulama.
- Açıklama/kategori arama, işlem türü ve ay filtresi.
- Filtrelenen kayıtlardan gelir, gider ve dönem farkı hesaplama.
- Tarayıcı localStorage alanında kalıcılık; tutarlar tam sayı kuruş olarak saklanır.
- Mobil uyumlu görünüm, klavye ile kullanılabilen form ve boş durumlar.

Veriler tarayıcı ve adres bazında saklanır. Bu sürümde sunucu veritabanı, kullanıcı girişi, fatura, grafik ve rapor dışa aktarımı bulunmaz. Gerçek işletme verisi yerine geliştirme verileri kullanın.

## Sonraki aşama

Ekip deneyimine ve ders gereksinimlerine göre backend/veritabanı seçmek; işlem kayıtlarını ilişkisel veritabanına taşımak. Arayüzde gelecek modüller bağlantı yerine yol haritası olarak gösterilir.
