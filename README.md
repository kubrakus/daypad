# Daypad

Mac'in için tek pencerelik çalışma alanı: dosyaların, notların, e-postan, takvimin, terminalin ve yanında çalışan bir asistan.

- **Düzenle:** Masaüstü ve İndirilenler'i kurallarla kategorilere ayırır. Önce önizleme gösterir. **Hiçbir şeyi silmez** ve her taşıma geri alınabilir.
- **Ara:** Dosya adı, dosya içeriği (PDF, Office, görsellerde OCR) ve Apple Notes içinde arar.
- **Kasa:** Kişisel dosyalar AES-256 şifreli bir alanda durur. Ekran paylaşımı modu (⌃⇧H) hassas içerikleri tek tuşla örter.
- **Notlar:** Apple Notes'u okur ve not ekler. Karalama defteri (⌃N), yapay zekâ ile README düzenine getirme ve 30 günlük çöp kutusu var.
- **Posta ve Takvim:** macOS Mail ve Takvim üzerinden çalışır. Daypad içinde okursun, yanıtlarsın, toplantılara katılırsın.
- **Terminal:** Bölünebilir paneller (⌘D / ⌘⇧D) ve kod blokları (⌃Space) var.
- **Asistan:** Soru-cevap, Türkçe↔İngilizce çeviri, sabah özeti, haftalık özet ve yapılacaklar.
- **Kısayollar:** Uygulamalar, adresler ve arama kısayolları (ör. `gh daypad`, `g arama`).

## Gizlilik
- Daypad yalnızca senin bilgisayarında çalışır. Sunucusu `127.0.0.1`'e bağlıdır ve bir erişim anahtarıyla korunur.
- Ayarların, notların, kuralların ve indeksin `~/Library/Application Support/Daypad` klasöründe durur. **Bu paketin içinde kimseye ait kişisel bilgi yoktur.**
- Yapay zekâ özellikleri, isteğe bağlı olarak senin kendi Claude Code hesabını kullanır. Dosyalarına erişim vermez.
- Taşıma, gönderme, silme ve ekleme gibi yan etkisi olan her eylem önce önizleme gösterir ve onayını ister.

## Gereksinimler
- macOS 12 veya üstü.
- Apple Komut Satırı Araçları (`xcode-select --install`). Python ve Swift derleyicisi bunlarla gelir.
- İsteğe bağlı:
  - [Claude Code](https://docs.claude.com/claude-code): yapay zekâ özellikleri için.
  - Google Chrome: site ikonları ve adres önerileri için.

## Kurulum
```bash
unzip Daypad-*.zip && cd Daypad-*/
./install.sh
```
Kurulum betiği:
1. Daypad'i `~/.daypad` klasörüne kopyalar.
2. Yardımcı araçları derler.
3. `~/Applications/Daypad.app` uygulamasını oluşturur.
4. İstersen Daypad'i oturum açılışında başlatır.
5. Uygulamayı açar.

İlk açılışta **kurulum sihirbazı** seni karşılar:
1. Dil, adın ve avatarın.
2. Renk ve tema.
3. Adresler ve kısayollar.
4. Yapay zekâ: Claude Code, API anahtarıyla Anthropic / OpenAI / Gemini ya da bilgisayarında çalışan bir model (Ollama, LM Studio).
5. Uygulamaların: bilgisayarında bulunan Posta, Takvim, Slack ve Spotify/Müzik'i Daypad'e eklemek isteyip istemediğini sorar.
6. İzinler ve gizlilik.

Kurulu uygulamaları ayrıca eklemen gerekmez: üstteki arama tümünü bulur (ör. "hesap" → Hesap Makinesi).

Bunların tümünü sonradan **Ayarlar** ve **Bağlantılar** ekranlarından değiştirebilirsin.

**⌥Space** her yerden Daypad'i gösterir ya da gizler. Dock'ta tutmak için ikona sağ tıklayıp Seçenekler › Dock'ta Tut'u seç.

## İzinler (macOS sorar ya da Ayarlar'dan verilir)
| Özellik | İzin |
|---|---|
| Posta, Slack bildirimleri | Sistem Ayarları › Gizlilik › **Tam Disk Erişimi** › Daypad'i çalıştıran uygulama |
| Takvim / toplantılar | İlk kullanımda “Daypad Takvim” erişim ister |
| Apple Notes | İlk kullanımda Otomasyon izni ister |

## Eklentiler
Slack, Müzik, Posta ve Takvim birer eklentidir. Kapalı bir eklenti ne arayüzde görünür ne de arka planda çalışır. **Ayarlar › Eklentiler**'den açıp kapatabilirsin.

## Kaldırma
1. Uygulamayı Çöp'e at: `~/Applications/Daypad.app`.
2. Oturum açılışında başlatmayı kapat: `~/.daypad/install-app.sh --uninstall-login`.
3. Kodu kaldırmak için `~/.daypad` klasörünü sil.
4. Verilerini (ayarlar, notlar dizini, kasa) de kaldırmak istersen `~/Library/Application Support/Daypad` klasörünü sil. Kasa `~/Daypad/Kasa.sparsebundle` dosyasındadır.

## Geliştiren
Daypad, [Kübra Kuş](https://github.com/kubrakus) tarafından geliştirildi.

## Lisans
[Apache License 2.0](LICENSE). Kullanabilir, değiştirebilir ve dağıtabilirsin. Dağıttığın ya da türettiğin her sürümde `LICENSE` ve `NOTICE` dosyalarını, içlerindeki atıfla birlikte korumalısın. Paketle gelen üçüncü taraf yazılımlar `THIRD_PARTY_NOTICES.txt` dosyasında listelidir.
