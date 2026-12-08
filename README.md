# Ekstre Analiz — kredi kartı harcama takibi

Bu araç, Gmail'e gelen banka ekstresi PDF'lerini **salt okuma** yetkisiyle indirir ve satır satır ayrıştırır. Harcamaları kategorilere ayırır ve sonucu tek dosyalık, çevrimdışı çalışan bir HTML uygulamasında gösterir: ay sekmeleri, banka bazında ve toplu görünüm, kategori dağılımı.

Bütün işlem bilgisayarda yapılır. Hiçbir veri harici bir servise gönderilmez.

## Desteklenen ekstreler

| Banka | Kart | Kaynak |
|---|---|---|
| Ziraat Bankası | Bankkart | Bankanın e-ekstre maili |
| İş Bankası | Maximum | Bankanın maili veya İşCep'ten kendine gönderilen PDF |
| Akbank | Axess | Akbank uygulamasından kendine gönderilen PDF (konu: "Axess Hesap Özetiniz") |
| VakıfBank | Bankomat | Bankanın alışveriş özeti maili |

Akbank PDF'lerindeki EBCDIC (cp1026) yazı tipi kodlaması `akbank_metin.py` ile çözülür.

## Akış

```
indir.py      Gmail -> raw/ ve manual/ (birikimli; aynı mail tekrar indirilmez)
ayristir.py   PDF -> output/islemler_ham.csv + output/mutabakat.csv (ekstre toplamıyla karşılaştırma)
kategorile.py kurallar -> output/transactions.csv (aylar ekstre dönemine göre)
analiz.py     özet -> output/analiz.json
uygulama.py   uygulama_sablon.html + veri -> output/harcama.html
dogrula.py    toplam kontrolü, PDF'ten rastgele örnek doğrulama, kişisel veri taraması
calistir.py   hepsini sırayla çalıştırır (--ac: sonunda uygulamayı açar)
```

## Kurulum

1. Python 3.11+ ve gerekli paketler:
   ```
   pip install google-api-python-client google-auth-oauthlib pdfplumber pikepdf
   ```
2. Google Cloud'da Gmail API'yi etkinleştirin. "Desktop app" türünde bir OAuth istemcisi oluşturup `credentials.json` olarak bu klasöre koyun. Yalnızca `gmail.readonly` kapsamı kullanılır.
3. `ayarlar.ornek.json` dosyasını `ayarlar.json` olarak kopyalayın. Kart son 4 hanelerini ve takip başlangıç tarihini girin.
4. İsterseniz `category_rules.ornek.csv` dosyasını `category_rules.csv` olarak kopyalayıp kendi kurallarınızı ekleyin. Dosya yoksa örnek kurallar kullanılır.
5. Çalıştırın:
   ```
   python calistir.py --ac
   ```
   İlk çalıştırmada tarayıcıda Google izni istenir.

Kartla ödenmeyen harcamalar `elle_harcamalar.csv` dosyasına elle eklenebilir. Biçimi `elle_harcamalar.ornek.csv` dosyasında görebilirsiniz.

## Gizlilik

`.gitignore` şu dosya ve klasörleri depo dışında tutar: `credentials.json`, `token.json`, `ayarlar.json`, kişisel `category_rules.csv`, `elle_harcamalar.csv` ve `raw/`, `manual/`, `decrypted/`, `output/` klasörleri.

Şifreli PDF'lerin şifresi `getpass` ile terminalden sorulur ve hiçbir yere kaydedilmez. Çıktılarda kart numarasının yalnızca son 4 hanesi yer alır.
