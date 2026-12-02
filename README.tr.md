# Daypad

**İş gününün tamamı tek pencerede**: dosyalar, notlar, posta, takvim, terminal ve bir şey yapmadan önce soran bir asistan.

🇬🇧 [English README](README.md)

![Daypad ana sayfa](docs/screenshots/tr/home.png)

- **Düzenle:** Masaüstü ve İndirilenler'i kurallarla klasörlere ayırır; kendi kurallarını da ekleyebilirsin ("adında *fatura* geçenler → şu klasör"). Önce her zaman önizleme gösterir, **hiçbir şeyi silmez** ve her taşıma geri alınabilir.
- **Ara:** Dosya adları, dosya içerikleri (PDF, Office, görsellerdeki yazı) ve notların. Kurulu uygulamalar da bulunur ("hesap" → Hesap Makinesi).
- **Kasa:** Kişisel dosyaların AES-256 şifreli bir alanda durur. **Paylaşım modu** (⌃⇧H) ekran paylaşırken hassas içeriği örter; macOS'ta paylaşım başlayınca kendiliğinden açılır.
- **Notlar:** Daypad notları, Apple Notlar (macOS), herhangi bir Markdown klasörü (Obsidian, Notepad++…), Notion ya da OneNote (Windows). Karalama defteri (⌃N), yapay zekâyla düzenleme ve PDF'e aktarma.
- **Posta ve Takvim**: macOS'ta Daypad'den çıkmadan okursun, yanıtlarsın, toplantı davetlerine cevap verirsin, toplantılara katılırsın. Windows'ta klasik Outlook gelen kutusu ve takvim aboneliği (Google, Outlook, iCloud), salt okunur.
- **Terminal:** Yerleşik; bölünebilir paneller (⌘D / ⌘⇧D) ve kod blokları (⌃Space).
- **Asistan:** Yapılacaklar, sabah özeti, haftalık özet, Türkçe ↔ İngilizce çeviri. Bir şeyi değiştiren her eylem önce gösterilir ve ancak sen onaylarsan yapılır.
- **Eklentiler:** Slack bildirimleri ve müzik çalar (Spotify / Müzik); yalnızca sen açarsan.
- **Yapay zekâ isteğe bağlı:** Claude Code, Anthropic / OpenAI / Gemini API anahtarı ya da kendi bilgisayarında çalışan bir model (Ollama, Apple çipli Mac'te oMLX, LM Studio). Kurulum sihirbazı Ollama'yı senin için kurabilir. Geri kalan her şey yapay zekâ olmadan çalışır.
- **Diller:** Türkçe ve İngilizce.

<table><tr><td width="33%"><img src="docs/screenshots/tr/organize.png" alt="Düzenle: hiçbir şey taşınmadan önce önizleme"><br><sub>Düzenle: hiçbir şey taşınmadan önce önizleme</sub></td><td width="33%"><img src="docs/screenshots/tr/assistant.png" alt="Asistan: bir şey yapmadan önce sorar"><br><sub>Asistan: bir şey yapmadan önce sorar</sub></td><td width="33%"><img src="docs/screenshots/tr/vault.png" alt="Kasa: AES-256 şifreli"><br><sub>Kasa: AES-256 şifreli</sub></td></tr></table>

| Platform | Durum |
|---|---|
| **macOS 12+** | Tüm özellikler. `Daypad.dmg` Apple çipli Mac için; Intel Mac'te Terminal ile kur |
| **Windows 10 / 11** | Önizleme: düzenleme, arama, kasa, notlar, terminal (PowerShell), yapılacaklar, asistan, yapay zekâ. Posta (klasik Outlook) ve takvim aboneliği salt okunur; Slack bildirimleri ve müzik kontrolleri eklenti olarak var |
| Linux | Deneysel, kaynaktan çalıştırılır |

### Beta özellikler
Bunlar çalışıyor ve otomatik testlerden geçiyor, ama henüz gerçek kullanımda az denendi. Uygulamada yanlarında **beta** etiketi var. Bir sorun görürsen [GitHub'da bildir](https://github.com/kubrakus/daypad/issues).

| Özellik | Not |
|---|---|
| Notion notları | Kendi Notion entegrasyon anahtarın gerekir |
| OneNote notları (Windows) | OneNote masaüstü uygulaması (Microsoft 365 / 2016); Mağaza sürümü desteklenmez |
| oMLX yerel model (macOS, Apple çip) | Geliştiricisinin Homebrew deposundan kurulur; macOS 15 ve sonrası |
| Toplantı davetine yanıt (macOS Posta) | Yanıt, standart takvim yanıtı olarak e-postayla gider; Google Takvim, Outlook ve Apple Takvim'in işlemesi beklenir |

---

## Kurulum

### macOS
1. [Releases](https://github.com/kubrakus/daypad/releases) sayfasından **`Daypad.dmg`**'yi indir (Apple çipli Mac, macOS 12+).
2. Aç ve **Daypad**'i **Uygulamalar** klasörüne sürükle.
3. Daypad'i aç. Uygulama henüz Apple tarafından onaylanmadığı için macOS ilk seferde *geliştiriciyi doğrulayamadığını* söyler: **Sistem Ayarları › Gizlilik ve Güvenlik**'i aç, aşağı kaydır ve **Yine de Aç**'a tıkla. macOS bunu bir daha sormaz.

Python, Komut Satırı Araçları ya da Terminal gerekmez: Daypad'in kullandığı her şey uygulamanın içinde.

#### Ya da Terminal ile kur
```bash
git clone https://github.com/kubrakus/daypad.git
cd daypad
./install.sh
```
Ya da repoyu ZIP olarak indir (**Code › Download ZIP**), aç ve klasörün içinde `./install.sh` çalıştır.

Kurulum betiği:
1. Eksikse **Apple Komut Satırı Araçları**'nı ister (Python ve Swift derleyicisi bununla gelir). Kurduktan sonra `./install.sh`'yi yeniden çalıştır.
2. Daypad'i `~/.daypad` klasörüne kopyalar ve küçük yardımcılarını derler (metin çıkarma / OCR, uygulama simgeleri, takvim).
3. Uygulamayı `~/Applications/Daypad.app` olarak oluşturur.
4. Daypad'in oturum açılışında arka planda başlayıp başlamayacağını sorar.
5. Daypad'i açar. **Karşılama sihirbazı** dil, ad, renk, adresler, yapay zekâ ve Mac'inde bulduğu uygulamalar için seni yönlendirir.

**⌥Space** Daypad'i her yerden gösterir ya da gizler. Dock'ta tutmak için: simgeye sağ tıkla › Seçenekler › Dock'ta Tut.

### Windows
1. [Releases](https://github.com/kubrakus/daypad/releases) sayfasından **`Daypad-Setup.exe`**'yi indir.
2. Çalıştır. Yalnızca senin kullanıcın için kurulur, **yönetici izni istemez**.
3. Kurulum dosyası henüz kod imzalı olmadığı için Windows **"Windows bilgisayarınızı korudu"** (SmartScreen) uyarısı gösterebilir: **Ek bilgi › Yine de çalıştır**.

Daypad, Windows 10 ve 11 ile birlikte gelen Microsoft Edge WebView2'yi kullanır.

---

## Kurulumdan sonra elle yapılacaklar

Daypad yalnızca senin izin verdiğin şeyleri okur. macOS ve Windows bu izinleri kendileri sorar; bu liste sürpriz yaşamaman için burada.

### macOS
| Ne için | Ne yapmalı |
|---|---|
| **Posta, Slack bildirimleri** | Sistem Ayarları › Gizlilik ve Güvenlik › **Tam Disk Erişimi** › **Daypad**'i aç. Listede yoksa **+** ile `~/Applications/Daypad.app`'i ekle. Sonra Daypad'den çık (menü çubuğu › Çık) ve yeniden aç. |
| **Notlar, Mail, Spotify / Müzik, iTerm** | İlk kullanımda macOS *"Daypad, … uygulamasını denetlemek istiyor"* diye sorar → **İzin Ver**. "İzin Verme" dediysen: Sistem Ayarları › Gizlilik ve Güvenlik › **Otomasyon** › Daypad. |
| **Takvim** | İlk seferde *"Daypad Takvim"* takvim erişimi ister → **İzin Ver**. Sonradan: Gizlilik ve Güvenlik › **Takvimler**. |
| **Bildirimler** | Sorulduğunda Daypad bildirimlerine izin ver (Sistem Ayarları › Bildirimler › Daypad). |
| **Yapay zekâ (isteğe bağlı)** | Ya [Claude Code](https://code.claude.com/docs)'u kurup bir kez `claude` ile giriş yap, ya da Daypad'de **Bağlantılar › Yapay zekâ**'dan bir API anahtarı (macOS Anahtar Zinciri'nde saklanır) ya da yerel model adresi ekle. |
| **Eklentiler** | Slack, Müzik, Posta ve Takvim **Ayarlar › Eklentiler**'den açılıp kapatılır. |

### Windows
| Ne için | Ne yapmalı |
|---|---|
| **İlk açılış** | SmartScreen çıkarsa: **Ek bilgi › Yine de çalıştır** (yukarıda). |
| **Bildirimler** | Ayarlar › Sistem › Bildirimler › Daypad'e izin ver. |
| **Yapay zekâ (isteğe bağlı)** | Daypad'de **Bağlantılar › Yapay zekâ**: bir API anahtarı (Windows Kimlik Bilgisi Yöneticisi'nde saklanır) ya da Ollama'nın `http://localhost:11434/v1` gibi bir yerel model adresi ekle. |
| **Windows ile başlat** | Kurulumda "Oturum açılışında başlat"ı seç ya da sonradan Başlangıç klasörüne kısayol ekle. |

---

## Verilerin nerede
İnternet gerektiren bir özelliği açmadıkça hiçbir şey bilgisayarından çıkmaz: çevrim içi bir yapay zekâ sağlayıcısı, Gmail, Notion, takvim aboneliği ya da yerel yapay zekâ modeli indirme (Ollama, Hugging Face).

| | macOS | Windows |
|---|---|---|
| Ayarlar, arama indeksi | `~/Library/Application Support/Daypad` | `%APPDATA%\Daypad` |
| Düzenlenen dosyalar | `~/Daypad` | `%USERPROFILE%\Daypad` |
| Notlar | Apple Notlar ya da `~/Daypad/Notlar` (Markdown dosyaları) | `%USERPROFILE%\Daypad\Notlar` (Markdown dosyaları) |
| Kasa | `~/Daypad/Kasa.sparsebundle` (şifreli disk imajı) | `%USERPROFILE%\Daypad\Kasa.dpvault` (her dosya ayrı şifreli) |
| Uygulama | `/Applications/Daypad.app` (DMG) ya da `~/.daypad` ve `~/Applications/Daypad.app` (Terminal ile kurulum) | `%LOCALAPPDATA%\Programs\Daypad` |

## Gizlilik
- Daypad, `127.0.0.1`'e bağlı ve bir erişim anahtarıyla korunan küçük bir yerel sunucu çalıştırır; başka bilgisayarlardan erişilemez.
- **Hiçbir şey silinmez.** Taşımalar önizlenir ve geri alınabilir. Silinen notlar geri alınabileceğin bir çöp klasörüne gider.
- Bir yapay zekâ sağlayıcısına metin gönderilmeden önce parola ya da token'a benzeyen değerler `[gizli]` ile değiştirilir. Yapay zekâ dosyalarına erişemez ve komut çalıştıramaz.
- API anahtarları düz dosyada değil, macOS Anahtar Zinciri'nde ya da Windows Kimlik Bilgisi Yöneticisi'nde saklanır.

## Kaldırma
- **macOS (DMG):** Daypad'i Uygulamalar klasöründen Çöp Sepeti'ne sürükle. Ayarların `~/Library/Application Support/Daypad` içinde kalır.
- **macOS (Terminal ile kurulum):** `~/.daypad/uninstall.sh` çalıştır. Uygulamayı, oturum açılışı kaydını ve `~/.daypad`'i Çöp Sepeti'ne taşır; ayarlarını sıfırlamak isteyip istemediğini sorar.
- **Windows:** Ayarlar › Uygulamalar › Daypad › Kaldır. Kaldırıcı, ayarlarını sıfırlamak isteyip istemediğini sorar.
- Ayarları sıfırlamak onları silmez: tarihli bir `yedek` adıyla yanına taşınır ve bir sonraki açılışta karşılama sihirbazı baştan açılır. Kaldırmadan baştan başlamak için: Ayarlar › Daypad'i kaldır… › Ayarları sıfırla.
- Daypad klasöründeki dosyaların, notların ve kasan **asla silinmez**.

## Çeviri
Arayüz Türkçe yazılmıştır. Diğer diller `ui/i18n/<dil>.json` dosyalarında durur (`"Türkçe metin": "çeviri"`). Yeni bir dil eklemek için `en.json`'u kopyala, değerleri çevir ve bir pull request aç.

## Kaynaktan derleme
- **macOS:** `./install.sh` (ek paket gerekmez; sistemin Python'unu kullanır). `Daypad.dmg` derlemek için: `pip install -r packaging/macos/requirements.txt`, ardından `packaging/macos/build.sh`. Her gönderimde DMG GitHub Actions'ta derlenir ve test edilir (`.github/workflows/macos.yml`).
- **Windows:** `pip install -r packaging/windows/requirements.txt`, ardından `python packaging/windows/desktop.py`. `main` dalına yapılan her gönderimde Windows kurulum dosyası GitHub Actions'ta derlenir ve test edilir (`.github/workflows/windows.yml`).

## Katkı
Çalıştırma, test ve değişiklik gönderme için [CONTRIBUTING.md](CONTRIBUTING.md)'ye bak.

## Geliştiren
Daypad, [Kübra Kuş](https://github.com/kubrakus) tarafından geliştirildi.

## Lisans
[Apache License 2.0](LICENSE). Kullanabilir, değiştirebilir ve dağıtabilirsin. Dağıttığın ya da türettiğin her sürümde `LICENSE` ve `NOTICE` dosyalarını, içlerindeki atıfla birlikte korumalısın. Paketle gelen üçüncü taraf yazılımlar `THIRD_PARTY_NOTICES.txt` dosyasında listelidir.
