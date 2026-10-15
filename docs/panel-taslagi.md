# Özet paneli — Taslak 0.2

Bu belge ekran ve davranış taslağıdır. Örnek tutarlar gerçek veri değildir.

## Amaç
İşletme sahibi kazancını, harcamalarını ve bekleyen tahsilatlarını tek ekranda görür.
İlk sürüm TL ve tahsilat/ödeme esaslı gelir-gider takibi kullanır.
Gösterilen kâr/zarar, bu takip yönteminin dönem farkıdır; resmî muhasebe bilançosu değildir.

## Yerleşim

```text
Sol menü       ÖZET PANELİ                   [Ay seçimi: Ekim 2026]
               [Gelir ekle] [Gider ekle] [Fatura oluştur]

               Toplam gelir | Toplam gider | Dönem farkı | Bekleyen tahsilat

               Aylık gelir-gider karşılaştırması (seçilen yıl)

               Giderlerin kategori dağılımı | Aylık kâr/zarar (seçilen yıl)

               Son işlemler                | Tahsilat bekleyen faturalar
```

Mobilde kartlar ve bölümler alt alta yerleşir. Görsel uygulama aşamasında yerleşim değişebilir.

## Kartlar

- Toplam gelir: Seçilen ayda tahsil edilen ve kaydedilen gelirlerin toplamı. Örnek: 45.000 TL.
- Toplam gider: Seçilen ayda ödenen ve kaydedilen giderlerin toplamı. Örnek: 28.000 TL.
- Kâr/zarar (dönem farkı): Gelir eksi gider. Örnek: 17.000 TL. Negatifse zarar etiketi gösterilir.
- Bekleyen tahsilat: Bugün itibarıyla tüm ödeme bekleyen faturaların toplamı. Örnek: 12.000 TL. Ay filtresinden bağımsız olduğu kartta açıkça yazılır.

İlk üç kart aynı ay filtresini kullanır. Kartlara tıklanınca ilgili filtrelenmiş liste açılır.

## Grafikler

1. Gelir-gider karşılaştırması: Seçilen yılın 12 ayı, her ay için iki sütun. Tahsilat ve ödeme tarihine göre hesaplanır.
2. Gider dağılımı: Seçilen ayın giderleri, kategori bazında halka grafik. Tutar ve yüzde açıklaması bulunur.
3. Kâr/zarar: Seçilen yılın aylık gelir eksi gider değerleri. Sıfır çizgisi ve negatif değerler görünür olmalıdır.

Ay seçimi kategori grafiğini ve ilk üç kartı; seçimin yılı yıllık grafikleri belirler. Başlıklar gösterilen dönemi açıkça belirtir.
Veri olmayan dönemlerde örnek veri çizilmez; açıklayıcı boş durum gösterilir.

## Listeler

- Son işlemler: Seçilen ayın son beş kaydı; tarih, açıklama, kategori, tür ve tutar. Tümünü gör bağlantısı bulunur.
- Bekleyen faturalar: Ay filtresinden bağımsız; vadesi geçenler önce, ardından en yakın vadeliler. Müşteri, fatura numarası, vade ve tutar gösterilir.
- Gecikme: Ödeme bekleyen faturanın vade tarihi bugünden önceyse gecikmiş etiketi gösterilir.

## Hızlı işlemler

- Gelir ekle: Gelir formunu açar.
- Gider ekle: Gider formunu açar.
- Fatura oluştur: Fatura formunu açar.
- Faturayı aç: Fatura ayrıntısına gider; tahsilat kaydı oradan oluşturulur.
- Raporları aç: Seçilen dönem rapor ekranına aktarılır; PDF/Excel indirme orada yapılır.

## Doğruluk ve kullanılabilirlik

- Fatura oluşturulması gelir sayılmaz; tahsilat gelir kaydını oluşturur.
- Tekrar tahsilat işlemi aynı faturaya ikinci gelir oluşturmamalıdır.
- Sayılar ve grafikler giriş yapan kullanıcının işletmesine ait kayıtlardan hesaplanır.
- Renkler metin etiketleriyle desteklenir; zarar yalnızca renkle anlatılmaz.
- Veri yükleniyor, veri yok ve yükleme hatası durumları ayrı gösterilir.
- Başlangıç bakiyesi ve hesap hareketleri olmadan kasa/banka bakiyesi gösterilmez.

## Sonraki kararlar

Teknoloji seçimi, teslim tarihi ve ekip deneyimi netleşince veritabanı alanları ile uygulama görevleri planlanacak.
