# Hesap — Online Accounting System

Küçük işletmelerin gelir-gider takibi yapabildiği, fatura kesebildiği ve mali durum özetlerini grafiklerle gördüğü üniversite ders projesi. Uygulama; kullanıcı hesabı, müşteri yönetimi, fatura/tahsilat akışı, **Chart.js** ile çizilen analitik özet grafikleri ve Excel/PDF rapor dışa aktarımını tek bir sistemde sunar.

## Özellikler

- Kullanıcı adı ve şifreyle kayıt olma, giriş yapma ve oturumu kapatma.
- Mevcut şifreyi doğrulayarak şifre değiştirme; kullanıcının diğer cihazlardaki oturumları kapanır.
- Şifre unutulduğunda tek kullanımlık kurtarma koduyla yeni şifre belirleme.
- İşletmeler arasında izole muhasebe verileri (`business_id`); bir işletmede birden çok kullanıcı, bir kullanıcıda birden çok işletme.
- Davet koduyla üye ekleme ve üç rol: yönetici, düzenleyici, salt okunur. Kayıtlarda ekleyen ve son değiştiren görünür.
- Şifrelerin PBKDF2-SHA256 ile hash'lenerek saklanması.
- Gelir ve gider ekleme, düzenleme ve silme; kategorize edilmiş ilişkisel SQLite kaydı.
- Raporlar sayfası: seçilen tarih aralığının özeti, özet PDF'i, işlem ve fatura CSV'si. Özet kartlarına tıklanınca ilgili filtreli liste açılır.
- CSV dosyasından önizlemeli işlem ve müşteri aktarma; olası tekrarlar işaretlenir ve seçilmeden aktarılmaz.
- Tek komutla veritabanı yedeği alma ve geri yükleme (`database/backup.py`).
- Gelir ve gider kategorilerini ekleme, yeniden adlandırma ve silme; silinen kategorinin kayıtları seçilen kategoriye taşınır.
- Müşteri (`customers`) ekleme, arama, düzenleme ve silme.
- İşletmenin ve müşterilerin adres, vergi dairesi ve vergi/T.C. kimlik numarası; her fatura ve PDF'i, kesildiği günkü bilgileri saklar.
- Fatura (`invoices`) ve satır kalemleri (`invoice_items`) oluşturma, vade ve durum (`unpaid`, `partially_paid`, `paid`, `cancelled`) takibi.
- TL, ABD doları, euro ve sterlin ile işlem ve fatura. Kur elle girilir; tahsilat ve iadenin kendi kuru vardır, raporlar TL karşılığıyla toplanır. Kur farkı ayrıca kaydedilmez.
- İşletme ve yıl bazında kesintisiz artan fatura numarası (`FTR-2026-001`); ön ek İşletme Ayarları sayfasından değiştirilir.
- Fatura detay penceresinden fatura düzenleme, iptal etme, silme ve PDF indirme (tahsilat girilmiş faturalar düzenlenemez ve silinemez).
- Gelir-gider ve fatura listelerinin başlığındaki **CSV indir** düğmeleri (gelir-gider dışa aktarımı seçili tür ve ay filtresini uygular).
- Fatura tahsilatı (`invoice_payments`) girildiğinde otomatik olarak gelir (`income`) hareketi oluşturma.
- Tahsilatın tamamını veya bir kısmını iade etme (`invoice_refunds`); iade "İadeler" kategorisinde gider olur. Tahsilatı olan fatura, tutar onaylanınca iade edilerek iptal edilir.
- **Chart.js** grafikleri (sütun, çizgi, halka) için 12 aylık gelir/gider/kâr-zarar serisi ve kategori bazlı gider dağılımı analitik API'si. Grafikler açık/koyu temaya göre yeniden renklenir.
- Gelir-gider ve fatura listelerini Microsoft Excel uyumlu CSV (UTF-8 BOM) ve A4 PDF formatında dışa aktarma.
- Sunum ve geliştirme için tek komutla demo hesabı ve 12 aylık zengin demo verisi yükleme (`database/seed_demo.py`).
- Tercihi tarayıcıda hatırlanan açık ve koyu tema, mobil uyumlu arayüz.

## Teknolojiler

- **Ön yüz:** HTML, CSS, JavaScript, **Chart.js 4.5** (MIT lisanslı yerel kopya: `vendor/chart.umd.js`; internet bağlantısı gerekmez)
- **Sunucu ve API:** Python, Flask, ReportLab (PDF üretimi)
- **Veritabanı:** İlişkisel SQLite (`PRAGMA foreign_keys = ON`, kuruş cinsinden `INTEGER` tutarlar)

## Gereksinimler

- Python 3.12 (`.python-version`; en az 3.11 gerekir)
- `pip`
- Güncel bir web tarayıcısı

## Kurulum ve çalıştırma

PowerShell veya terminalde proje klasörüne gidin ve ilk kullanımda şu komutları çalıştırın:

```powershell
python -m pip install -r requirements.txt
python database/init_db.py
python server.py
```

`init_db.py` yalnızca tabloları kurar; hesap oluşturmaz. Giriş ekranındaki **Hesap oluştur** seçeneğiyle kendi hesabınızı açın.

Sunum veya geliştirme ortamında demo hesabını ve 12 aylık örnek verileri yüklemek için:

```powershell
python database/seed_demo.py
```

> **Uyarı:** Demo işletmesinde kayıt varsa komut hiçbir şeyi değiştirmeden durur. `python database/seed_demo.py --reset` ise demo işletmesinin **bütün müşteri, fatura, tahsilat ve işlemlerini siler** ve örnek veriyi yeniden yükler. Silmeden önce veritabanının tam kopyası `database/backups/` klasörüne alınır (bu klasör Git'e eklenmez). Geri dönmek için [yedeği yükleyin](#yedekleme-ve-geri-yükleme). Diğer hesapların kayıtlarına dokunulmaz.

Tarayıcıda [http://127.0.0.1:5500](http://127.0.0.1:5500) adresini açın. Uygulamayı `python -m http.server` veya Live Server ile başlatmayın; arayüzün kayıt API'si Flask sunucusu üzerinden çalışır.

## Yedekleme ve geri yükleme

Bütün veriler tek bir dosyadadır: `database/hesap.db` (veya `HESAP_DB_PATH`). `backups/` klasörü bu dosyanın yanında oluşturulur. Yedek almak için sunucuyu durdurmanız gerekmez:

```powershell
python database/backup.py al                      # database/backups/ klasörüne tarihli bir kopya
python database/backup.py al D:/yedekler/hesap.db # veya seçtiğiniz yeni bir dosyaya
```

Dosyayı elle kopyalamak yerine bu komutu kullanın; komut SQLite'ın yedekleme API'siyle, o sırada yapılan yarım bir yazmayı içermeyen tutarlı bir kopya alır. Yedekte bütün işletmelerin kayıtları ve şifre özetleri bulunur: güvenli bir yerde, tercihen başka bir diskte saklayın.

Geri yüklemek için:

1. Sunucuyu durdurun (`Ctrl+C`).
2. `python database/backup.py yukle <yedek dosyası>` komutunu çalıştırın.
3. Sunucuyu yeniden başlatın ve kayıtlarınızı kontrol edin.

Veritabanı yedekteki hâline döner; yedekten sonra eklenen kayıtlar kaybolur. Bu yüzden komut önce geçerli veritabanının kopyasını `database/backups/` klasörüne alır ve yolunu yazar. Eski sürümden alınmış yedekler yüklenirken güncellenir. Dosya bozuksa veya bir Hesap yedeği değilse hiçbir şey değişmez.

## Yapılandırma ve güvenlik

Sunucu, proje klasöründeki `.env` dosyasını (varsa) açılışta otomatik okur; örnek için `.env.example` dosyasına bakın.

| Değişken | Açıklama |
| --- | --- |
| `HESAP_SECRET_KEY` | Oturum çerezlerini imzalayan gizli anahtar. Üretimde zorunludur. |
| `HESAP_HTTPS` | `1` ise üretim modu: `Secure` çerez, hata ayıklayıcı kapalı, demo hesabıyla giriş engelli, HSTS başlığı açık ve `HESAP_SECRET_KEY` zorunlu. |
| `HESAP_DB_PATH` | Veritabanı dosyasının yolu. Varsayılan `database/hesap.db`. Klasör önceden var olmalıdır; yoksa sunucu başlamaz. Yedekleme ve kurulum komutları da bu dosyayı kullanır. |
| `HESAP_PROXY_COUNT` | Uygulamanın önündeki güvenilen ters proxy sayısı. Varsayılan `0`: `X-Forwarded-For` başlığı yok sayılır. |

`HESAP_SECRET_KEY` tanımlı değilse (yalnızca geliştirme) sunucu rastgele bir anahtar üretir ve `database/.secret_key` dosyasına kaydeder; böylece sunucu yeniden başladığında oturumlar düşmez. Kodda sabit bir varsayılan anahtar yoktur. Rastgele anahtar üretmek için: `python -c "import secrets; print(secrets.token_hex(32))"`

Bir adresten aynı kullanıcı adına 1 dakikada 10, bütün kullanıcı adlarına toplam 50 hatalı giriş yapılırsa yeni denemeler `429` alır; başarılı girişler sayılmaz. Kayıt isteklerinde sınır adres başına dakikada 10'dur. Şifre değiştirirken mevcut şifre, adresten bağımsız olarak hesap başına dakikada 10 kez hatalı girilebilir; kurtarma kodu oluşturma da aynı sayacı kullanır. Kurtarma koduyla şifre yenilemede giriştekiyle aynı sınırlar (10 ve 50) ayrıca sayılır. Uygulama bir proxy arkasındaysa `HESAP_PROXY_COUNT` değerini ayarlayın; yoksa bütün ziyaretçiler aynı adresten geliyor görünür. Sayaçlar bellekte tutulur: sunucu yeniden başlayınca sıfırlanır ve birden çok sunucu işlemi arasında paylaşılmaz.

Yanıtlarda `Content-Security-Policy` başlığı gönderilir: tarayıcı yalnızca uygulamanın kendi script ve stil dosyalarını çalıştırır. Bu yüzden HTML'e satır içi `<script>`, `<style>`, `style="..."` veya `onclick="..."` eklemeyin; çalışmazlar. `HESAP_HTTPS=1` iken `Strict-Transport-Security` başlığı da (1 yıl) gönderilir.

## Yayına alma

Adımlar, alan adı sunucuya yönlendirilmiş bir Ubuntu 24.04 (Python 3.12) sunucusu içindir. Uygulamayı Gunicorn çalıştırır; HTTPS sertifikasını Caddy kendisi alır ve yeniler. Güvenlik duvarında 80 ve 443 numaralı bağlantı noktaları açık olmalıdır.

1. Paketleri, uygulamanın kendi kullanıcısını ve kodu kurun:

   ```bash
   sudo apt update && sudo apt install -y git python3-venv caddy curl
   sudo useradd --system --home-dir /opt/hesap --shell /usr/sbin/nologin hesap
   sudo git clone https://github.com/aydemiralp0/online-accounting-system-web.git /opt/hesap
   cd /opt/hesap
   sudo python3 -m venv venv
   sudo venv/bin/python -m pip install -r requirements.txt
   ```

2. Ayarları yazın. Gizli anahtar burada bir kez üretilir; değişirse bütün oturumlar kapanır:

   ```bash
   sudo tee .env > /dev/null <<EOF
   HESAP_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
   HESAP_HTTPS=1
   HESAP_PROXY_COUNT=1
   HESAP_DB_PATH=/var/lib/hesap/hesap.db
   EOF
   sudo chown root:hesap .env && sudo chmod 640 .env
   ```

3. Servisi başlatın. `/var/lib/hesap` klasörünü servis, veritabanını uygulama ilk açılışta oluşturur:

   ```bash
   sudo cp deploy/hesap.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now hesap
   curl http://127.0.0.1:8000/healthz      # {"status":"ok"}
   ```

4. `/etc/caddy/Caddyfile` dosyasının içeriğini kendi alan adınızla değiştirin ve `sudo systemctl restart caddy` çalıştırın. Komut hata verirse `sudo journalctl -u caddy -e` nedenini gösterir; `address already in use`, 80 veya 443 numaralı bağlantı noktasını Nginx ya da Apache gibi başka bir programın kullandığı anlamına gelir:

   ```text
   hesap.example.com {
       request_body {
           max_size 31MB
       }
       reverse_proxy 127.0.0.1:8000
   }
   ```

   `max_size`, uygulamanın kendi gövde sınırının (yaklaşık 30 MB) biraz üstündedir; daha küçük yazılırsa büyük CSV dosyaları aktarılamaz.

`https://` adresini açıp hesabınızı oluşturun. Kayıt ekranı adresi bilen herkese açıktır; her yeni hesap yalnızca kendi işletmesini görür.

- **Veriler:** Uygulama klasörünün dışındaki `/var/lib/hesap/hesap.db` dosyasındadır; servisin veya sunucunun yeniden başlatılması ve güncellemeler onu silmez.
- **Yedek:** `cd /opt/hesap && sudo -u hesap venv/bin/python database/backup.py al`. Kopyayı sunucunun dışında da saklayın. Geri yüklerken önce `sudo systemctl stop hesap` ile servisi durdurun.
- **Güncelleme:** Önce yedek alın, sonra `/opt/hesap` içinde `sudo git pull`, `sudo venv/bin/python -m pip install -r requirements.txt` ve `sudo systemctl restart hesap` çalıştırın.
- **Hata kayıtları:** `sudo journalctl -u hesap -e`
- **Tek işlem:** `gunicorn.conf.py` bir işlem ve sekiz iş parçacığı kullanır. `workers` değerini artırmayın; giriş sınırı sayaçları işlemler arasında paylaşılmaz.

## Veritabanı güncellemeleri

Açılışta `hesap.db` otomatik olarak güncellenir (`database/init_db.py` içindeki `migrate_schema`). Eski sürümde KDV, `KDV (%20)` adlı ayrı bir fatura kalemi olarak saklanıyordu; bu satırlar silinip faturanın diğer kalemlerinin KDV oranına dönüştürülür ve fatura toplamları değişmez. Dönüştürme yalnızca tutarı birebir uyuşan satırlarda yapılır.

KDV oranı artık fatura yerine kaleme aittir (`invoice_items.vat_rate`). Faturanın eski oranı bütün kalemlerine kopyalanır ve `invoices.vat_rate` sütunu kaldırılır; mevcut faturaların tutarları ve durumları değişmez. Güncelleme tek işlemde yapılır: yarıda kesilirse dosya eski halinde kalır ve sonraki açılışta yeniden denenir. Güncellenen dosyayı uygulamanın eski bir sürümüyle açmayın; eski sürüm kalemlerin oranını görmez ve faturaları KDV'siz gösterir.

Kalem miktarı binde bir ölçeğinde tam sayı olarak saklanır (`invoice_items.quantity_milli`, 1500 = 1,5) ve her kalemin birimi vardır (`unit`). Eski kalemlerin miktarı aynı kalır, birimi "adet" olur; fatura tutarları değişmez.

Yeni faturaların numarasını sunucu verir (`FTR-2026-001`). Eski faturaların numarası değişmez; `-2026-012` gibi biten eski numaralar o yılın sırasına sayılır ve yeni numaralar onlardan sonra gelir.

Mevcut bütün işlem ve faturalar TL kabul edilir (`currency = TRY`, kur 1); tutarları değişmez.

Adres ve vergi bilgisi alanları eski veritabanlarına boş olarak eklenir. Bu sürümden önce kesilmiş faturalar, düzenlenmedikçe işletmenin ve müşterinin güncel bilgilerini gösterir.

Silinen işlem, müşteri, kategori, fatura, tahsilat, iade ve davetin iç numarası (`id`) yeni bir kayda verilmez (`AUTOINCREMENT`). Eski veritabanında bu tablolar açılışta aynı kayıtlarla yeniden kurulur. Yedek geri yüklenince numaralar da yedekteki yerinden devam eder; geri yüklemeden sonra açık kalan sekmeleri yenileyin.

## Otomatik Testler

Backend API uçlarının ve veritabanı izolasyonunun doğruluğunu test etmek için:

```powershell
python -m unittest discover tests -v
```

### Tarayıcı testleri

`e2e/` klasöründeki testler giriş, işlem, fatura ve tahsilat akışlarını gerçek tarayıcıda dener. Beklenmeyen bir konsol veya CSP hatası da testi düşürür. Gereken paketler yalnızca geliştirme içindir; uygulamayı çalıştırmak için kurulmaz:

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover e2e -v
```

Tek dosya için `-p test_invoices.py` ekleyin. Uygulama geçici bir klasördeki kopyasından ve boş bir veritabanıyla çalışır; `database/hesap.db` ve `.env` dosyalarınız okunmaz ve değişmez.

| Değişken | Açıklama |
| --- | --- |
| `E2E_BROWSER_CHANNEL` | Chromium indirmek yerine kurulu tarayıcıyı kullanır, ör. `$env:E2E_BROWSER_CHANNEL = "msedge"` |
| `E2E_ARTIFACTS` | Düşen testlerin ekran görüntüsü ve izi bu klasöre yazılır. İz dosyası `python -m playwright show-trace <dosya>.zip` ile açılır. |

### Kod denetimi

Python için Ruff (`ruff.toml`), JavaScript için ESLint (`eslint.config.mjs`, Node.js gerekir) kullanılır. İkisi de yalnızca olası hataları arar, biçimi değiştirmez:

```powershell
python -m ruff check .
npm ci
npx eslint app.js login.js
```

Birim testleri, tarayıcı testleri ve denetim her push'ta GitHub Actions'ta çalışır. [Yayına alma](#yayına-alma) bölümündeki komutlar da temiz bir Ubuntu 24.04 makinesinde denenir. CI'da düşen tarayıcı testlerinin ekran görüntüsü ve izi, çalışmanın sayfasındaki `e2e-artifacts` dosyasından indirilebilir.

Her mevcut kullanıcı kendi işletmesinin yöneticisi olur (`business_members`). Eski kayıtların ekleyeni ve değiştireni bilinmediği için boş kalır.

## Hesaplar

Kurulum hazır hesap açmaz. Yalnızca demo veri scripti (`database/seed_demo.py`) bir geliştirme hesabı oluşturur:

- Kullanıcı adı: `user`
- Şifre: `user`

Bu şifre herkesçe bilinir; bu yüzden `HESAP_HTTPS=1` iken bu hesapla giriş engellenir. Eski sürümün `init_db.py` ile açtığı `user` hesabı silinmez, ama aynı kural ona da uygulanır. Bu hesabı üretimde kullanacaksanız şifresini `HESAP_HTTPS=1` ayarını açmadan önce değiştirin; ayar açıldıktan sonra `user` şifresiyle giriş yapılamadığı için şifre uygulamadan değiştirilemez.

Giriş ekranındaki **Hesap oluştur** seçeneğiyle yeni hesap açılabilir. Kullanıcı adı 3–40 karakter uzunluğunda olmalı ve İngilizce harf, sayı ya da alt çizgi içermelidir. Yeni hesap şifresi 8–128 karakter olmalıdır.

### Üyeler ve roller

**İşletme Ayarları** sayfasında yönetici bir rol seçip davet kodu oluşturur ve kodu davet ettiği kişiye iletir. Kod bir kez kullanılır ve 7 gün geçerlidir; oluşturan kişi yöneticilikten çıkarsa hemen geçersiz olur. Davet edilen kişi kodu **Hesap oluştur** ekranında veya hesabı varsa kendi İşletme Ayarları sayfasında yazar.

| Rol | Yapabildikleri |
| --- | --- |
| Yönetici | Her şey: kayıtlar, işletme bilgileri, üyeler ve davetler |
| Düzenleyici | İşlem, kategori, müşteri, fatura, tahsilat ve iade kayıtları |
| Salt okunur | Yalnızca görüntüleme ve indirme |

Son yönetici çıkarılamaz ve rolü değiştirilemez. Birden çok işletmesi olan kullanıcı, menüdeki **İşletme değiştir** kutusuyla geçiş yapar.

### Kurtarma kodu

Kayıt sırasında `XXXX-XXXX-XXXX-XXXX` biçiminde bir kurtarma kodu verilir. Şifrenizi unutursanız kullanıcı adınız ve bu kodla yeni şifre belirlersiniz. Kod tek kullanımlıktır: kullanınca eski oturumlar kapanır ve yeni bir kod verilir.

- Kodu güvenli bir yerde saklayın. Veritabanında yalnızca özeti tutulur; kod yeniden gösterilemez.
- Bu özellikten önce açılmış hesapların ve demo hesabının kodu yoktur. Oturum açıkken mevcut şifrenizle kod oluşturabilir veya kaybettiğiniz kodu yenileyebilirsiniz.
- Şifrenizi unuttuysanız ve kodunuz kaybolduysa ya da hiç kod almadıysanız hesap bu yolla kurtarılamaz.
- Şifre değiştirmek kodu geçersiz kılmaz. Şifrenizi başkası öğrendiyse (ör. demo hesabını kendi hesabınız yapıyorsanız) şifreden sonra kodu da yenileyin.

## Proje yapısı

```text
online-accounting-system-web/
├── database/
│   ├── backup.py            # Yedek alma ve geri yükleme komutları
│   ├── init_db.py           # SQLite tablolarını kurar ve günceller (hesap oluşturmaz)
│   ├── seed_demo.py         # Sunum ve test için 12 aylık örnek veri yükleyici
│   └── schema.sql           # İlişkisel tablo tanımları (13 tablo)
├── deploy/
│   └── hesap.service        # Üretim sunucusunun systemd servisi
├── docs/
│   ├── api.md               # Detaylı REST API referansı ve ER diyagramı
│   └── panel-taslagi.md     # Özet paneli ve davranış taslağı
├── e2e/                     # Tarayıcı testleri (Playwright)
├── hesap/                   # Sunucu kodu (Flask Blueprint'leri)
│   ├── api_request.py       # JSON gövdelerini okur, geçersiz karakterleri reddeder
│   ├── app.py               # Uygulamayı kurar, Blueprint'leri ve hata yanıtlarını bağlar
│   ├── auth.py              # Giriş, kayıt, şifre ve kurtarma kodu uçları
│   ├── billing.py           # Adres ve vergi bilgisi kuralları, faturada saklanan taraf bilgileri
│   ├── business.py          # İşletme bilgileri uçları
│   ├── categories.py        # Gelir ve gider kategorisi uçları
│   ├── codes.py             # Kurtarma ve davet kodlarının biçimi
│   ├── config.py            # Dosya yolları, .env ve HESAP_* ayarları
│   ├── currency.py          # Para birimleri, kur ve TL karşılığı
│   ├── customers.py         # Müşteri uçları
│   ├── dates.py             # Türkiye tarihi ve ay adları
│   ├── db.py                # Veritabanı bağlantısı ve Türkçe arama
│   ├── errors.py            # JSON hata yanıtları
│   ├── health.py            # Sağlık kontrolü ucu (`/healthz`)
│   ├── imports.py           # CSV'den işlem ve müşteri aktarma uçları
│   ├── invoices.py          # Fatura ve tahsilat uçları, KDV ve toplam hesabı
│   ├── members.py           # Üye, rol, davet ve işletme değiştirme uçları
│   ├── pages.py             # HTML sayfaları ve statik dosyalar (her dosyanın kendi yolu vardır)
│   ├── pagination.py        # Listelerin ortak sayfalaması (`limit`, `page`)
│   ├── pdf.py               # Fatura ve özet PDF çizimi
│   ├── reports.py           # CSV ve PDF indirme uçları
│   ├── security.py          # Oturum, giriş sınırı ve güvenlik başlıkları
│   ├── summary.py           # Özet hesapları (panel, Raporlar sayfası ve özet PDF'i aynı fonksiyonu kullanır)
│   └── transactions.py      # Gelir-gider uçları
├── tests/                   # Otomatik birim ve entegrasyon testleri
├── vendor/
│   ├── fonts/               # DejaVu Sans 2.37 (PDF'lere gömülür) ve lisansı
│   ├── chart.umd.js         # Chart.js 4.5.1 (yerel kopya, CDN gerekmez)
│   └── LICENSE-chartjs.md   # Chart.js MIT lisansı
├── app.js                   # Arayüz davranışı ve API çağrıları
├── favicon.svg              # Sekme simgesi
├── index.html               # Gelir-gider ve muhasebe ekranı
├── login.html               # Giriş ve kayıt ekranı
├── login.js                 # Giriş ve kayıt ekranının davranışı
├── server.py                # Giriş dosyası: sunucuyu başlatır (`python server.py`)
├── gunicorn.conf.py         # Üretim sunucusunun ayarları
├── .python-version          # Kullanılan Python sürümü
├── styles.css               # Açık/koyu tema ve duyarlı stiller
├── requirements.txt         # Sürümleri sabitlenmiş Python bağımlılıkları
├── requirements-dev.txt     # Tarayıcı testleri ve Ruff (yalnızca geliştirme)
├── ruff.toml                # Python denetim kuralları
├── eslint.config.mjs        # JavaScript denetim kuralları
└── package.json             # ESLint sürümleri (yalnızca geliştirme)
```

Yerel veritabanı `database/hesap.db` dosyasında oluşturulur; bu dosya Git'e eklenmez.

## API uçları

Detaylı istek/yanıt şemaları ve ER diyagramı için **[`docs/api.md`](docs/api.md)** belgesini inceleyin.

| Yöntem | Yol | Açıklama |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Yeni kullanıcı oluşturur; davet kodu (`invite_code`) yoksa yeni işletme açar, varsa davet edilen işletmeye katar |
| `POST` | `/api/auth/login` | Kullanıcı oturumu açar |
| `POST` | `/api/auth/logout` | Kullanıcı oturumunu kapatır |
| `POST` | `/api/auth/password` | Şifreyi değiştirir ve kullanıcının diğer oturumlarını kapatır |
| `POST` | `/api/auth/recovery-code` | Mevcut şifreyle yeni kurtarma kodu oluşturur |
| `POST` | `/api/auth/recover` | Kurtarma koduyla yeni şifre belirler ve oturum açar |
| `GET` | `/api/auth/me` | Oturumdaki kullanıcıyı, açık işletmeyi, rolünü, işletmelerini ve kurtarma kodu olup olmadığını döner |
| `GET` | `/api/business` | İşletmenin faturalarda görünen adını, adresini, vergi bilgilerini ve fatura numarası ön ekini döner |
| `PUT` | `/api/business` | İşletme bilgilerini günceller (yönetici) |
| `POST` | `/api/businesses/join` | Davet koduyla bir işletmeye katılır |
| `POST` | `/api/businesses/switch` | Kullanıcının başka bir işletmesini açar |
| `GET` | `/api/members` | Açık işletmenin üyelerini ve rollerini listeler |
| `PUT`, `DELETE` | `/api/members/<user_id>` | Üyenin rolünü değiştirir veya üyeyi çıkarır (yönetici) |
| `DELETE` | `/api/members/me` | Açık işletmeden ayrılır |
| `GET`, `POST` | `/api/invites` | Kullanılmamış davetleri listeler, yeni davet kodu oluşturur (yönetici) |
| `DELETE` | `/api/invites/<id>` | Daveti iptal eder (yönetici) |
| `GET` | `/api/transactions` | İşlemleri listeler; arama (`?q=`), tür (`type`), kategori (`category_id`) ve aya (`month`) göre filtreler, sayfalanabilir (`limit`, `page`) |
| `POST` | `/api/transactions` | Gelir veya gider kaydı ekler |
| `PUT` | `/api/transactions/<id>` | İşlem kaydını günceller |
| `DELETE` | `/api/transactions/<id>` | İşlem kaydını siler |
| `POST` | `/api/transactions/import` | Tarayıcıdaki eski (`localStorage`) kayıtları, işletmenin hiç işlemi yoksa tek seferde içe aktarır |
| `POST` | `/api/imports/transactions/preview`, `/api/imports/customers/preview` | CSV dosyasını denetler ve önizleme döner; kayıt eklemez |
| `POST` | `/api/imports/transactions`, `/api/imports/customers` | Seçilen kayıtları ekler (ya hep ya hiç) |
| `GET` | `/api/categories` | Gelir ve gider kategorilerini kayıt sayılarıyla listeler (`?type=`) |
| `POST` | `/api/categories` | Yeni kategori ekler |
| `PUT` | `/api/categories/<id>` | Kategorinin adını değiştirir |
| `DELETE` | `/api/categories/<id>` | Kategoriyi siler; kayıtlarını seçilen kategoriye (`?move_to=`) taşır |
| `GET` | `/api/customers` | Müşterileri listeler ve filtreler (`?q=`), sayfalanabilir (`limit`, `page`) |
| `GET` | `/api/customers/options` | Seçim kutuları için bütün müşterileri yalnızca `id` ve `name` ile döner |
| `POST` | `/api/customers` | Yeni müşteri ekler |
| `PUT` | `/api/customers/<id>` | Müşteri bilgilerini günceller |
| `DELETE` | `/api/customers/<id>` | Müşteri kaydını siler |
| `GET` | `/api/invoices` | Faturaları listeler; arama (`?q=`), müşteri, durum (`overdue` dahil), ay ve vade aralığına (`due_from`, `due_to`) göre filtreler, sayfalanabilir (`limit`, `page`) |
| `GET` | `/api/invoices/<id>` | Fatura detayını, kalemlerini, orana göre KDV dökümünü (`vat_breakdown`), tahsilatlarını ve saklanan işletme/müşteri bilgilerini döner |
| `POST` | `/api/invoices` | Fatura ve satır kalemlerini oluşturur; her kalemde `vat_rate` (0, 1, 10 veya 20) zorunludur, miktar `quantity_milli` (1500 = 1,5) ve `unit` ile verilir |
| `PUT` | `/api/invoices/<id>` | Fatura ve kalemlerini günceller |
| `POST` | `/api/invoices/<id>/cancel` | Faturayı iptal eder; tahsilat varsa onaylanan tutarı (`refund_cents`) iade eder |
| `DELETE` | `/api/invoices/<id>` | Tahsilatsız faturayı siler |
| `POST` | `/api/invoices/<id>/payments` | Faturaya tahsilat ekler ve seçilen kategoride (`category_id`, isteğe bağlı) otomatik gelir kaydı oluşturur |
| `DELETE` | `/api/invoices/<id>/payments/<payment_id>` | Tahsilatı, oluşturduğu gelir kaydını ve fatura durumunu geri alır |
| `POST` | `/api/invoices/<id>/refunds` | Tahsilatın bir kısmını veya tamamını iade eder ve gider kaydı açar |
| `DELETE` | `/api/invoices/<id>/refunds/<refund_id>` | İadeyi ve gider kaydını siler |
| `GET` | `/api/dashboard/summary` | Chart.js grafikleri ve özet kartları için analitik veri döner |
| `GET` | `/api/reports/transactions/export` | İşlemleri, listeyle aynı filtreleri uygulayarak Excel uyumlu CSV olarak indirir |
| `GET` | `/api/reports/invoices/export` | Faturaları, listeyle aynı filtreleri uygulayarak Excel uyumlu CSV olarak indirir |
| `GET` | `/api/reports/invoices/<id>/pdf` | Faturayı A4 PDF belgesi olarak indirir |
| `GET` | `/api/reports/summary` | Seçilen tarih aralığının mali özetini döner |
| `GET` | `/api/reports/summary/pdf` | Seçilen tarih aralığının mali özet raporunu PDF olarak indirir |

Bu uygulama eğitim amaçlı bir üniversite ders projesidir; resmî muhasebe veya vergi beyanı yerine geçmez.
