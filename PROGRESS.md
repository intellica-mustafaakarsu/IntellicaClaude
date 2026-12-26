# PROGRESS

## Durum (2026-12-27)

**Teslim: 28 Aralık 2026.** Kalan iş: deponun herkese açılması ve teslim formu.
Her adım ayrı commit, öncesinde `pytest -q`.

| | Adım | Durum |
|---|---|---|
| A | `INTENT.md`: sorular, kullanıcının kendi sözleri, onay | tamam |
| B | `AGENTS.md`: `CLAUDE.md` içeriği taşınır, ortam tanımı güncellenir, otomatik izleme istisnası eklenir | tamam |
| C | Demo senaryolarının genel finans/İK DWH'ına çevrilmesi, eski örnek adlarının temizliği, temiz git geçmişi | tamam |
| D | Eval seti (10 sentetik vaka) ve `python -m triage_agent eval` | tamam; iki tam ölçüm yapıldı, ikincisinde hedef tuttu |
| E | Ortak hazırlık ve maskeleme düzeltmesi, Streamlit arayüzü (yalnızca localhost), sonra Outlook maili | tamam; gerçek Airflow bağlantısı ve gerçek mail denendi |
| F | README: Context / Action / Control, tek komut, eval özeti | tamam |
| G | Video (HyperFrames) | tamam: `docs/demo.mp4` |

Süre yetmezse önce otomatik izleme, sonra Trace sekmesindeki ayrıntılar kısılır; A-D ve temel arayüz kısılmaz.

## Kararlar

- **Ollama (yerel) ile devam:** veri bilgisayardan çıkmıyor, API anahtarı yok. Bedeli yavaşlık (teşhis başına birkaç dk).
  Arayüzde sadece seçilen hatalar teşhis edilir, tahmini süre gösterilir. Sağlayıcı soyutlaması kodda kalır.
- **Hedef sistem:** şirket içi DWH/raporlama projesinin Airflow sunucusu (Docker, Airflow 2.9).
- **`MAIL_TO`:** kullanıcı `.env`'ye kendisi yazar.
- **Otomatik izleme:** varsayılan kapalı, yalnızca arayüz açıkken çalışır; `AGENTS.md`'ye istisna olarak yazılır.
- **Maskeleme açığı** düzeltilecek: task bilgisi ve araç hata mesajları da `redact()`'ten geçecek.

## Geliştirme günlüğü

### 13-23 Aralık: ilk sürüm ve gerçek ortam
- Agent döngüsü, araçlar, hafıza, trace ve CLI yazıldı; gerçek Airflow 2.9 ve yerel modelle denendi.
- **Ters giden:** Ollama'nın 4096 token'lık varsayılanı logu sessizce kesti. 16K bağlamlı model kopyası ve kesilme uyarısı eklendi.
- **Ters giden:** Küçük model araç çağrısını bazen düz metin olarak yazdı. Metinden araç çağrısı çıkaran yedek yol eklendi.

### 26 Aralık: plan ve kararlar
- Claude API'ye geçiş planlandı, sonra iptal edildi (gerekçe "Kararlar"da).
- Gmail/SMTP yerine Outlook seçildi: saklanacak şifre kalmıyor, mail kullanıcının kendi hesabından gidiyor.
- **Ters giden:** Yeni Outlook'un COM desteklemediği görüldü; klasik Outlook'a hesap eklemek gerekti.

### 27 Aralık: geliştirme
- `INTENT.md` kullanıcının cevaplarından yazıldı ve onaylandı. Demo verisi genel finans/İK örneğine çevrildi.
- **Güvenlik düzeltmesi:** task bilgisi ve araç hata mesajları maskelenmeden modele gidiyordu; ikisi de maskeleniyor.
- **Düzeltme:** model son adımda boş teşhis gönderince rapor boş kalıyordu; eksik alanlar artık dürüst varsayılanlarla doluyor.
- **Düzeltme:** Airflow listesi, sunucu sayfa boyunu küçültürse erken kesiliyordu; artık toplam kayıt sayısına bakılıyor.
- Eval vakaları ve beklenen cevaplar ölçümden önce commit'lendi.
- Arayüz gerçek tarayıcıda denendi. Otomatik izlemenin sayfa kapanınca durduğu ayrıca doğrulandı.
- Teşhisler tek işçili kuyrukta çalışıyor; yerel model aynı anda iki işi kaldırmıyor.
- Gerçek Airflow'a salt okunur bağlantı, DAG listesi ve tarih filtresi doğrulandı.
- Başkasının da kolayca çalıştırabilmesi için `python baslat.py` eklendi.
- `mail-test` gerçek Outlook ile denendi, mail düzgün geldi.
- **Ters giden:** ilk tam ölçümde hedef tutmadı (doğru satır 7/10, kategori 3/10). Model doğru satırı buluyor ama başına "Log:"
  ekleyerek ya da tırnakları değiştirerek yazıyordu; kategorilerin anlamı da ona hiç anlatılmamıştı.
- **Düzeltme:** kanıt logdaki gerçek satıra bağlanıyor, kategori anlamları ve son çalışmalar modele veriliyor. Beklenen cevaplar değişmedi.
- İkinci ölçüm: doğru satır 10/10, kategori 7/10; retry 6/8'den 5/8'e, kök neden 9/10'dan 8/10'a indi.
- **Ters giden:** gerçek modelle ekran kaydında testlerin görmediği üç kusur çıktı. Model önem derecesini "yüksek" (ü ile) yazınca
  arayüz "-", mail "Orta" gösteriyordu; raporların altında "None" yazısı vardı; uzun kategori adı kesiliyordu. Üçü de düzeltildi.
- Aynı kayıtta model bellek hatasını (`calc_headcount`, SIGKILL) zaman aşımı sandı; gösterdiği log satırı doğruydu, yorumu yanlıştı.
- README'deki ekranda model hatanın yerini doğru gösterdi ama çözümde yanlış kolonu önerdi. Ekran değiştirilmedi, README'de belirtildi.
- Video HyperFrames ile demo ekranlarından üretildi: altyazı, müzik ve geçişler var, gerçek Airflow görüntüsü yok.
- **Çözülmeyen:** son çalışmalar verildiği hâlde model geçici hatalarda "yeniden dene" demiyor.

## Açık işler ve bilinen sınırlar

- Yerel model yavaş: gerçek loglarda 6-21 dk ölçüldü.
- Maskeleme tablo adı, SQL ve sunucu adlarını kapatmaz; mail alıcısı buna göre seçilmeli.
- Outlook'a teslim edilen mailin karşıya ulaşması Outlook'un gönder/al işlemine bağlı.
- Çözüm adımlarının doğruluğu ölçülmüyor; model yanlış adım önerebiliyor.
- Eval vakaları sentetik ve her biri bir kez çalıştırılıyor. Düzeltmeler aynı vakalara bakılarak yapıldı; ikinci puan iyimser olabilir.
