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

## Eklenen Özellikler 
Kullanıcı kayıt formu oluşturulması

Kullanıcı Adı ve şifre alanlarının eklenmesi

Form doğrulamalarının yapılması

Kullanıcı adının daha önce kullanılıp kullanılmadığının kontrol edilmesi

Kullanıcı bilgilerinin veritabanına kaydedilmesi

Şifrelerin güvenli şekilde hash'lenmesi

Başarılı kayıt ve hata mesajlarının gösterilmesi
