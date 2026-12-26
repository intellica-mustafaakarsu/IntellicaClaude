# PROGRESS

## Durum (2026-12-26)

**Teslim: 28 Aralık 2026.** Sıradaki iş: D. Temiz git geçmişi kullanıcının deposu için onay bekliyor.
Dal: `feat/outlook-ve-arayuz`. Her adım ayrı commit, öncesinde `pytest -q`. Push yok.

| | Adım | Durum |
|---|---|---|
| A | `INTENT.md`: sorular, kullanıcının kendi sözleri, onay | tamam |
| B | `AGENTS.md`: `CLAUDE.md` içeriği taşınır, ortam tanımı güncellenir, otomatik izleme istisnası eklenir | tamam |
| C | Demo senaryolarının genel finans/İK DWH'ına çevrilmesi, eski örnek adlarının temizliği, temiz git geçmişi | dosyalar tamam, geçmiş onay bekliyor |
| D | Eval seti (10 sentetik vaka) ve `python -m triage_agent eval` | |
| E | Ortak hazırlık ve maskeleme düzeltmesi, Streamlit arayüzü (yalnızca localhost), sonra Outlook maili | |
| F | README: Context / Action / Control, tek komut, eval özeti | |
| G | Video (HyperFrames ya da brag) | |

Süre yetmezse önce otomatik izleme, sonra Trace sekmesindeki ayrıntılar kısılır; A-D ve temel arayüz kısılmaz.

## Kararlar

- **Ollama (yerel) ile devam:** veri bilgisayardan çıkmıyor, API anahtarı yok. Bedeli yavaşlık (teşhis başına birkaç dk).
  Arayüzde sadece seçilen hatalar teşhis edilir, tahmini süre gösterilir. Sağlayıcı soyutlaması kodda kalır.
  Ölçüm: kayıtlı 3 gerçek teşhis 6, 16 ve 21 dk sürdü. 10 vakalık eval bu hızla 1-3,5 saat alabilir; önce tek vaka ölçülür.
- **Hedef sistem:** şirket içi DWH/raporlama projesinin Airflow sunucusu (Docker, Airflow 2.9).
- **`MAIL_TO`:** kullanıcı `.env`'ye kendisi yazar.
- **Otomatik izleme:** varsayılan kapalı, yalnızca arayüz açıkken çalışır; `AGENTS.md`'ye istisna olarak yazılır.
- **Maskeleme açığı** düzeltilecek: task bilgisi ve araç hata mesajları da `redact()`'ten geçecek.

## C) Temizlik

- Eski örnek adları 13 dosyada geçiyor (README, demo DAG, senaryolar, 2 test dosyası); dosya adlarında ve commit mesajlarında yok.
- Senaryolar `daily_finance_load`, `stg.invoices`, `dwh.fact_expense`, `hr.fact_headcount` gibi genel adlarla yeniden yazılır.
  Sahte şifre açıkça sahte görünür (`Ornek!Sifre1`), IP'ler belge için ayrılmış aralıktan (`192.0.2.x`) seçilir.
- Geçmiş için öneri: C bitince tek commit'lik temiz geçmiş ve **yeni bir GitHub deposu**. Aynı depoya force-push
  yetmez; eski commit'ler SHA ile bir süre daha açılabilir. Eski depoyu silme kararı kullanıcıda, onaysız push yapılmaz.

## D) Eval

- 10 sentetik vaka: 4 demo + yetki, zaman aşımı, upstream bağımlılığı, disk/altyapı, tip uyuşmazlığı, belirsiz log.
- LLM'siz puanlama: kategori, `retry_recommended`, kök nedende beklenen anahtar kelimeler, logda doğrulanan kanıt oranı,
  hatanın gerçek log satırının gösterilip gösterilmediği. Hedef (`INTENT.md`): 10 vakanın en az 8'inde doğru satır.
- Beklenen cevaplar ölçümden önce commit'lenir, sonuca göre değiştirilmez. Sonuçlar `eval/results/` altında JSON ve tablo.
- Ayrı geçici hafıza kullanılır; önceki teşhisler ve tekrar kontrolü puanı etkilemez.
- Değerlendirme sekmesi kayıtlı sonuçları gösterir.

## Belgelerden ve bilgisayardan çıkanlar

| Konu | Bulgu | Plana etkisi |
|---|---|---|
| Outlook | Klasik Outlook (16.0, 64 bit) kurulu, yeni Outlook da var. Yeni sürüm COM nesne modelini desteklemiyor. **Klasik Outlook'ta kayıtlı profil bulunamadı (0)** | Mail göndermeden önce klasik Outlook'a şirket hesabı eklenmeli |
| Outlook güvenliği | Dışarıdan gelen programlar için, antivirüs durumu "iyi" değilse ya da şirket politikası varsa onay penceresi çıkabilir | İlk `mail-test`'te görülecek; güvenlik ayarı değiştirilmeyecek |
| pywin32 | 312, Python 3.9+ | Sanal ortamda postinstall betiği çalıştırılmaz |
| COM | Her thread'de ayrıca başlatılmalı | Gönderimde `CoInitialize` / `CoUninitialize` |
| Streamlit | 1.69.0, Python 3.11+ (bizde 3.13) | `streamlit>=1.69,<2` |
| Streamlit ağ ayarı | Varsayılan olarak tüm ağ arayüzlerini dinliyor, kullanım istatistiği gönderiyor | `.streamlit/config.toml`: `address="localhost"`, `gatherUsageStats=false` |
| `components.v1.html` | 1.56'dan beri kullanımdan kalkıyor | Mail önizlemesi `st.iframe` ile |
| AppTest | Tablo satırı seçme için belgelenmiş yöntem yok | Seçim mantığı ayrı fonksiyonda test edilir |
| Airflow 2.9 `/dags` | `limit` (varsayılan 100), `offset`, `only_active` | Airflow 3'te `only_active` yerine `exclude_stale`, varsayılan `limit` 50 |
| Airflow task listesi | `end_date_lte` var; `dag_run_id` için `~` geçerli | Tek DAG: `/dags/{dag_id}/dagRuns/~/taskInstances` |

## E) Ayrıntılar: Outlook ile e-posta

**Ortak hazırlık**
- Tarama ve teşhis akışı `triage_agent/service.py`'ye alınır; CLI ve arayüz aynı kodu kullanır.
- `get_password` ve `_provider` şu an `sys.exit` yapıyor ya da terminalde şifre soruyor; arayüzde uygulamayı kilitler.
  Arayüz için hata fırlatan, soru sormayan yol eklenir. Arayüzde şifre alanı olmaz, `sifre-kaydet` komutu gösterilir.
- Kural açığı: task bilgisi ve araç hata mesajları şu an `redact()`'ten geçmeden modele gidiyor; ikisi de maskelenir.

**`outlook` kanalı**
- `notify.py`'ye `send_summary(results, settings)`: bir taramadaki tüm teşhisler tek mailde. Konu: `[Airflow] 3 hata teşhis edildi`.
- HTML tablo düzeni ve satır içi stil kullanır (klasik Outlook flex/grid göstermez). Log ve model metni HTML olarak kaçışlanır,
  mailin tamamı `redact()`'ten geçer.
- Her hata için: DAG/task, kök neden, kanıt, çözüm adımları, retry önerisi, varsa kanıt/bağlam uyarısı.
- Alıcı çözülemezse mail gönderilmez, hata verilir. `Send()` başarılıysa "Outlook'a teslim edildi" yazılır; karşıya ulaştığı iddia edilmez.
- `MAIL_INCLUDE_LOG=true`: maskelenmiş log kuyruğu (`AGENT_LOG_TAIL_LINES`) geçici klasörden `.log` olarak eklenir, sonra silinir.
- Windows değilse, pywin32 ya da klasik Outlook yoksa Türkçe hata basılır; diğer kanallar devam eder.
- `.env.example`: `MAIL_TO=` boş, `MAIL_INCLUDE_LOG=false`. `requirements.txt`: `pywin32; sys_platform == "win32"`.
- CLI'da `triage` ve `watch`, `NOTIFY_CHANNELS` içinde `outlook` varsa mail atar (`watch` her turda tek özet). `demo` mail atmaz.

**`mail-test`**
- Klasik Outlook'ta profil yoksa pencere açıp beklemek yerine ne yapılacağını söyleyen hata verir.
- Demo loglarından hazır örnek teşhislerle, LLM çağırmadan **gerçek** bir mail gönderir. Konu `[TEST]` ile başlar.

## E) Ayrıntılar: Streamlit arayüzü (Outlook'tan önce yapılır)

**Airflow istemcisi (sadece GET)**
- `list_failed_task_instances(since, until=None, dag_id=None)` ve sayfalı `list_dags()`; mock istemcide de aynısı.
- Sayfalama `total_entries`'e göre biter; şu anki kod sunucu sayfayı 100'ün altında sınırlarsa erken duruyor.
  1000 kayıt sınırı aşılırsa arayüz "liste kesildi" der.
- Hata anahtarına `map_index` eklenir; şu an mapped task'lar birbirine karışıyor.

**`app.py`**
- Kenar çubuğu: mod seçimi; Airflow, Ollama (`/api/tags`, model yüklü mü) ve Outlook durumu. Durum kontrolü Outlook'u açmaz.
- Tarama: tarih aralığı, Tüm DAG'lar / Tek DAG, aranabilir DAG listesi, "Hataları listele".
- Tablo ve çoklu seçim, "Teşhis et", tahmini süre (önceki teşhislerin ortancası) ve hata başına ilerleme. Bir teşhis başarısız olursa diğerleri sürer.
- "Sonucu mail at" kutusu varsayılan kapalı. Rapor kartları tüm sonuçları gösterir.
- Sekmeler: Tarama, Geçmiş (çözüm notu eklenebilir), Trace (adım, araç, token, süre), Değerlendirme.

**Demo modu**
- Airflow ve Outlook gerekmez, mail yalnızca önizlenir. Teşhis için Ollama yine gerekir.
- Ayrı klasör ve veritabanı (`triage_data/demo`): videoda gerçek şirket kayıtları görünmez.
- Demo hataları 12-13 Aralık tarihli; bu modda varsayılan aralık son 7 gün yerine demo verisini kapsar.
- Tekrar çekim için "Önceki teşhisi kullanma" seçeneği (mevcut `force`).

**Otomatik izleme**
- `st.fragment(run_every=...)` ile kontrol, tek işçili kuyrukta teşhis; iki sekme açıksa aynı hata iki kez işlenmez.
- Açıldığı anda var olan hatalar atlanır, yalnızca yeniler işlenir. İşlenenler SQLite'ta tutulur, yeniden başlatınca tekrar mail gitmez.
- `AGENT_DEDUP_HOURS` içinde tekrarlayan aynı hata için yeni mail atılmaz. Teşhis ya da mail başarısızsa toplam 3 kez denenir.
- Sekme kapanınca durup durmadığı belgede net değil; denenip README'ye yazılacak.

## Test ve belgeler

- Mock'lu `win32com`: alıcı, konu, HTML kaçışı, maskeleme, ek var/yok, pywin32 yok, Windows değil, `Send` hatasında diğer kanallar.
- İstemci: `dag_id`, `end_date_lte`, sayfalama, v1/v2 farkı, yalnızca GET kullanıldığı.
- Arayüz: AppTest ile demo akışı, demoda Outlook'un hiç çağrılmadığı, izlemede tekrar ve yeniden deneme.
- README: `streamlit run app.py`, Outlook ayarı, kurs konuları, yalnızca demo modundan ekran görüntüleri.
- Commit öncesi değişikliklerde gerçek adres, şifre ve şirket verisi aranır.

## Kullanıcıdan gerekenler

- `.env`: `MAIL_TO`, `MAIL_INCLUDE_LOG`, `NOTIFY_CHANNELS`'a `outlook`.
- **Klasik Outlook'u bir kez açıp şirket hesabını eklemek** (şu an profil yok; yeni Outlook'taki oturum COM için geçerli değil). Gerçek `mail-test` göndermeden önce ayrıca haber verilir.
- Log eki ve mail tablo adı, SQL ve sunucu adı içerebilir; maskeleme bunları kapatmaz. Alıcı buna göre seçilmeli.
- Video için Node.js ve ffmpeg bu bilgisayarda bulunamadı; G adımında seçilen araca göre kurulum gerekebilir.
