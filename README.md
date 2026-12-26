# Airflow Hata Teşhis Agent'ı

Bir Airflow task'ı hata aldığında logu okuyan, gerekirse task geçmişine, DAG koduna ve geçmiş olaylara bakan,
**hatanın logdaki yerini, kök nedenini ve çözüm adımlarını** gösteren bir agent. Sonuç arayüzde, Outlook mailinde,
Teams/Slack'te ya da rapor dosyasında görünür. Agent Airflow'da hiçbir şeyi değiştirmez; karar kullanıcıdadır.

"Task failed" yerine şöyle bir sonuç hedeflenir:

> 🟠 **daily_finance_load.build_fact_expense**: `stg.invoices` tablosunda `cost_center_cd` kolonu `cost_center_code` olarak yeniden adlandırılmış.
> Yeniden denemek işe yaramaz. Adımlar: 1) kaynak şemayı kontrol et… 2) SQL'i güncelle…

Projenin amacı, sınırları ve başarı hedefi: [INTENT.md](INTENT.md)

## Tek komutla başlat

Gerekenler: Python 3.11+ ve çalışan [Ollama](https://ollama.com). API anahtarı ve Airflow gerekmez.

```bash
python baslat.py
```

Komut sanal ortamı kurar, `.env` dosyasını oluşturur, modeli hazırlar (ilk seferde yaklaşık 4,7 GB indirir) ve arayüzü
tarayıcıda açar. Demo modu örnek hatalarla gelir: **Hataları listele**, bir satır seç, **Teşhis et**.

![Demo modunda gerçek modelin ürettiği teşhis raporu](docs/teshis.png)

Bu ekran demo modunda gerçek yerel modelle alındı ve düzeltilmedi. Agent hatanın satırını doğru gösteriyor, ama 1. çözüm adımı
yanlış: doğru kolon `cost_center_code`. Öneriler uygulanmadan önce kontrol edilmelidir.

**Video demo (77 sn):** [docs/demo.mp4](docs/demo.mp4). Demo modunun gerçek ekranlarından, Claude Code ve HyperFrames ile
hazırlandı; modelin yaklaşık 8 dakikalık bekleme süresi kısaltıldı. Music: Sascha Ende, ende.app (CC BY 4.0).

---

## Elle kurulum

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
ollama pull qwen2.5:7b
printf 'FROM qwen2.5:7b\nPARAMETER num_ctx 16384\n' > Modelfile
ollama create qwen2.5:7b-16k -f Modelfile
streamlit run app.py
```

16K bağlamlı kopya gereklidir: Ollama'nın varsayılan penceresi 4096 token'dır, gerçek loglarda bu aşılınca sistem prompt'u ve
log **sessizce kesilir**. Agent bunu fark ederse raporda uyarır.

## Arayüz

Arayüze yalnızca bu bilgisayardan erişilebilir (`.streamlit/config.toml`).

- **Demo modu:** Airflow ve Outlook gerekmez, örnek hatalar gelir, mail yalnızca önizlenir. Teşhis için Ollama açık olmalı.
  Kayıtları ayrı klasördedir (`triage_data/demo`).
- **Gerçek Airflow:** tarih aralığı ve kapsam (tüm DAG'lar ya da tek DAG) seçilir, hatalar listelenir, seçilenler teşhis edilir.
- **Sekmeler:** Tarama, Geçmiş (çözüm notu eklenebilir), Trace (agent'ın her adımı), Değerlendirme (eval sonuçları).
- **Otomatik izleme:** varsayılan kapalı. Açıldığında var olan hatalar atlanır; yeni hatalar teşhis edilip tek özet mailde
  gönderilir. Aynı hata kısa sürede tekrarlarsa yeni mail atılmaz. Yalnızca sayfa açıkken çalışır, kapatınca durur.

Yerel model yavaştır; teşhis dakikalar sürer. Bu yüzden yalnızca seçilen hatalar teşhis edilir ve tahmini süre gösterilir.

### Komut satırından demo

```bash
python -m triage_agent demo --list                      # senaryoları gör
python -m triage_agent demo --scenario eksik_kolon      # tek senaryo
python -m triage_agent history                          # hafızadaki olaylar
```

Raporlar `triage_data/reports/`, her çalışmanın adım adım izi `triage_data/traces/` altına yazılır.

| Senaryo | Ne oluyor | Beklenen teşhis |
|---|---|---|
| `eksik_kolon` | Kaynakta kolon adı değişmiş | kod_hatasi, retry ❌ |
| `duplicate_key` | Güncellenen fatura kaydı aynı ID ile tekrar geliyor | veri_kalitesi, upsert önerisi |
| `trino_baglanti` | Trino gece yeniden başlıyor, aralıklı bağlantı reddi | kaynak_sistem, retry ✅ (geçmişte aralıklı) |
| `bellek` | Personel sayısı hesabı tüm tabloyu pandas'a çekiyor, SIGKILL | kaynak_yetersizligi, süre trendi artıyor |

## Gerçek Airflow'a bağlama

`.env` içinde `AIRFLOW_URL` ve `AIRFLOW_USER`'ı ayarlayın (Airflow 3 ise `AIRFLOW_API_VERSION=v2`).
Şifre dosyaya yazılmaz; işletim sisteminin şifre kasasına (Windows Credential Manager) bir kez kaydedilir:

```bash
python -m triage_agent sifre-kaydet   # şifre sorulur, ekranda görünmez
python -m triage_agent sifre-sil      # gerekirse kaldırmak için
```

**İstendiğinde çalıştırma (önerilen)**
```bash
python -m triage_agent son-hatalar --gun 7   # numaralı liste
python -m triage_agent triage --son          # en son hatayı teşhis et
python -m triage_agent triage --sec 3        # listedeki 3. hatayı teşhis et
```

**Sürekli izleme (opsiyonel)**
```bash
python -m triage_agent watch          # her 60 sn yeni failed task'ları yakalar
```

**Belirli bir task**
```bash
python -m triage_agent triage --dag daily_finance_load --run "scheduled__2026-12-12T03:00:00+00:00" --task build_fact_expense
```

**Yol 3: on_failure_callback**
Repoyu worker container'ına `/opt/airflow/triage-agent` olarak mount edin, `airflow_integration/triage_callback.py`
dosyasını `dags/` (ya da `plugins/`) altına koyun ve DAG'da `default_args={"on_failure_callback": triage_on_failure}` kullanın.
Canlı demo için `airflow_integration/triage_demo_dag.py` kasıtlı olarak 4 farklı hata üretir.

**Hafızayı besleme (insan geri bildirimi):**
```bash
python -m triage_agent resolve 3 "Kaynak sistem ID'yi güncellemede tekrar gönderiyor; INSERT yerine ON CONFLICT DO UPDATE yapıldı"
```
Aynı imzalı hata tekrar gelirse agent bu notu `search_past_incidents` ile görür.

## Outlook ile mail

Mail, bilgisayardaki **klasik Outlook** üzerinden kendi hesabınızla gider; şifre ya da SMTP ayarı gerekmez.
Yeni Outlook bu yöntemi (COM) desteklemez: klasik Outlook'u bir kez açıp hesabınızı ekleyin.

```bash
# .env:  MAIL_TO=...   MAIL_INCLUDE_LOG=true|false   NOTIFY_CHANNELS=console,file,outlook
python -m triage_agent mail-test     # demo verisiyle gerçek bir test maili gönderir
```

Bir taramadaki tüm teşhisler tek mailde toplanır. Maskeleme şifre, token ve e-postaları kapatır; **tablo adları, SQL ve
sunucu adları mailde kalır**, alıcıyı buna göre seçin. Windows dışında bu kanal kapalıdır, diğerleri çalışır.

**Teams:** Kanalda *Workflows → "Post to a channel when a webhook request is received"* ile bir webhook URL'i alın,
`TEAMS_WEBHOOK_URL`'e yazın, `NOTIFY_CHANNELS=console,file,teams` yapın.

---

## Mimari

```
 Airflow REST API (salt okunur)
        │  failed task
        ▼
 ┌─────────────── Harness ────────────────┐
 │ 1. log çek → gizli bilgileri maskele   │
 │ 2. hata imzası → son 6 saatte aynısı?  ├──► evet: eski teşhisi kullan (LLM yok)
 │ 3. Agent döngüsü (en fazla 8 adım)     │
 │    LLM ⇄ araçlar:                      │
 │     • search_log / get_log_section     │
 │     • get_task_history                 │
 │     • get_dag_source                   │
 │     • search_past_incidents (SQLite)   │
 │     • submit_diagnosis (JSON şema)     │
 │ 4. kanıt satırları logda var mı?       │
 │ 5. hafızaya yaz + trace (JSONL)        │
 └────────────────────────────────────────┘
        ▼
 Arayüz / Outlook / Teams / Slack / Markdown rapor
```

| Dosya | Görev |
|---|---|
| `triage_agent/agent.py` | Sistem prompt'u, agent döngüsü, adım sınırı, doğrulama |
| `triage_agent/tools.py` | Araç tanımları ve şemaları, çıktı kısaltma |
| `triage_agent/airflow_client.py` | Airflow 2/3 REST istemcisi + demo için mock |
| `triage_agent/memory.py` | Olay hafızası, hata imzası (fingerprint), benzerlik araması |
| `triage_agent/redact.py` | Şifre, token, e-posta maskeleme |
| `triage_agent/trace.py` | Adım adım izleme, token/süre ölçümü |
| `triage_agent/providers/` | Claude ve OpenAI uyumlu sağlayıcılar (yerel model dahil) |
| `triage_agent/notify.py`, `mail.py` | Markdown rapor, Teams Adaptive Card, Slack, Outlook özet maili |
| `triage_agent/service.py` | Arayüz ve CLI'ın ortak akışı, otomatik izleme |
| `triage_agent/evaluation.py`, `eval/` | Sentetik vakalar, puanlama, sonuçlar |
| `app.py` | Streamlit arayüzü |

## Değerlendirme

Yerel model (qwen2.5:7b-16k) ile iki tam ölçüm, 10 sentetik vaka, her biri bir kez. Hedef: en az 8 vakada doğru log satırı.

| Ölçüt | İlk ölçüm | Düzeltmelerden sonra |
|---|---|---|
| **Doğru log satırı** | 7/10 (hedef tutmadı) | **10/10 (hedef tuttu)** |
| Kategori | 3/10 | 7/10 |
| Yeniden deneme kararı | 6/8 | 5/8 |
| Kök neden | 9/10 | 8/10 |
| Ortalama puan | 65 | 78 |
| Vaka başına ortalama süre | 365 sn | 375 sn |

**Arada ne değişti:** agent, modelin küçük farklarla yazdığı kanıtı logdaki gerçek satıra bağlıyor; kategorilerin anlamı ve
task'ın son çalışmaları modele baştan veriliyor.

**Sonucu okurken:**
- Düzeltmeler aynı 10 vakanın ilk sonuçlarına bakılarak yapıldı; ikinci puan bu yüzden iyimser olabilir.
- Retry kararı ve kök neden birer vaka geriledi. Vakalar birer kez çalıştığı için bu fark rastlantı da olabilir, gerileme de.
- Zayıf yerler: geçici üç hatanın üçünde de "yeniden dene" önerilmedi ve log nedeni göstermediğinde (`belirsiz`) model
  "bilinmiyor" demek yerine tahmin etti.
- Çözüm adımlarının doğruluğu puanlanmıyor; yanlış adım önerebildiği görüldü. Bu yüzden son karar kullanıcıdadır.

![Arayüzdeki Değerlendirme sekmesi](docs/degerlendirme.png)

Vaka bazında sonuçlar: [ilk ölçüm](eval/results/20261227-000748_qwen2.5-7b-16k.md),
[ikinci ölçüm](eval/results/20261227-010849_qwen2.5-7b-16k.md).

```bash
python -m triage_agent eval                  # 10 vaka
python -m triage_agent eval --vaka yetki     # tek vaka
```

Puanlamada LLM kullanılmaz. Her vakada dört şeye bakılır: agent hatanın gerçek log satırını gösterdi mi, kategori doğru mu,
"yeniden dene" kararı doğru mu, kök neden beklenen kelimeleri içeriyor mu. Beklenen cevaplar (`eval/expected.json`)
ölçümden önce yazıldı ve sonuca göre değiştirilmedi. Vakalar sentetik ve az sayıda; sonuç gerçek hatalardaki başarının kanıtı değildir.

## Kurs konuları ve projede nerede kullanıldıkları

**Context**

| Konu | Nerede |
|---|---|
| System prompt | `triage_agent/agent.py`, `SYSTEM_PROMPT`: görev, çalışma sırası, "kanıtı birebir kopyala", "emin değilsen söyle" kuralları |
| Context engineering | Logun tamamı yerine son 80 satır gider, gerisi istenirse araçla aranır; araç çıktıları kısaltılır (`tools.py`); bağlam kesilirse fark edilip raporda uyarılır |
| Hafıza | `triage_agent/memory.py`: SQLite'ta geçmiş olaylar ve insanın yazdığı çözüm notları. Benzer olaylar hata imzası ve kelime benzerliğiyle bulunur; embedding kullanılmaz |

**Action**

| Konu | Nerede |
|---|---|
| Tool'lar | `triage_agent/tools.py`: JSON şemalı 6 araç. Teşhis de bir araçla (`submit_diagnosis`) yapılandırılmış olarak alınır |
| Agent | `triage_agent/agent.py`: düşün, araç çağır, gözlemle döngüsü; hangi araca bakacağına model karar verir |
| Headless agent | Arayüzsüz çalışır: `python -m triage_agent triage --son`, `watch`, `eval` |

**Control**

| Konu | Nerede |
|---|---|
| Harness | Adım sınırı, zorunlu bitiş, tekrar eden hatada modeli atlama, kanıtın logda doğrulanması, maskeleme, salt okunur araçlar |
| Observability | `triage_agent/trace.py`: her model ve araç çağrısı JSONL olarak kaydedilir; arayüzde Trace sekmesi |
| Evaluation | `triage_agent/evaluation.py` ve `eval/`. **Derinlemesine ele alınan konu**, aşağıda |

### Derinlemesine konu: evaluation harness

- **Ayrılmış veri:** 10 vaka ve beklenen cevaplar koddan ayrı durur ve ilk ölçümden önce commit'lendi.
- **LLM'siz, tekrarlanabilir puanlama:** satır, kategori, retry kararı ve kök neden ayrı ayrı ölçülür; hakem model yoktur.
- **Aldatmaya kapalı:** uydurma satır sayılmaz, logun yarısını kanıt diye göndermek de "yeri gösterdi" sayılmaz.
- **Yalıtılmış:** her vaka boş hafızayla başlar; önceki teşhisler puanı etkilemez.
- **Belirsizlik de sınanır:** `belirsiz` vakasında doğru cevap "bilinmiyor" demektir.
- **Uzun ölçüme dayanıklı:** sonuç her vakadan sonra diske yazılır, tek vakanın hatası ölçümü durdurmaz.

## Neden bu araçlar

| Araç | Neden |
|---|---|
| Ollama + qwen2.5:7b | Loglar bilgisayardan çıkmaz, API anahtarı ve ücret yok. Tool calling destekler ve sıradan bir bilgisayarda çalışır. Bedeli yavaşlık |
| Framework'süz agent döngüsü | Döngü yaklaşık 200 satır; adım sınırı, zorunlu bitiş ve kanıt kontrolü doğrudan görülüp test edilebiliyor |
| OpenAI uyumlu API | Ollama, vLLM ya da başka bir sağlayıcıya yalnızca `.env` ile geçilir; Claude için ayrı sağlayıcı hazır |
| Streamlit | Tablo, ilerleme ve izleme ekranı tek Python dosyasında; ayrı bir web sunucusu gerekmez |
| SQLite, JSONL | Tek kullanıcı için kurulum gerektirmeyen hafıza ve trace |
| keyring | Airflow şifresi dosyada değil, işletim sisteminin şifre kasasında |
| pywin32 + Outlook | Mail kullanıcının kendi hesabından gider; saklanacak SMTP şifresi yok |

## Bilinçli tasarım kararları

- **Agent Airflow'da hiçbir şeyi değiştiremez.** Retry önerir ama yapmaz. Otomatik retry kolay eklenir, fakat
  yanlış teşhisle bir yükleme iki kez çalışırsa veri çiftlenebilir; bu karar insanda kalmalı.
- **Yerel model (Ollama):** veri bilgisayardan çıkmıyor, API anahtarı yok; bedeli yavaşlık. Sağlayıcı soyutlaması durduğu için
  ileride Claude API gibi hızlı bir modele geçilebilir; o zaman loglar dışarı gideceğinden önce şirket onayı gerekir.
- **Maliyet:** Tipik teşhis 2–4 LLM çağrısı. Aynı hata tekrar edince LLM çağrılmaz.

## Testler

```bash
pytest -q
```
Testler gerçek LLM yerine sırası önceden yazılmış sahte bir LLM kullanır: döngü, araçlar, maskeleme,
hafıza, tekrar tespiti ve adım sınırı API anahtarı olmadan doğrulanır.

## Sonraki adımlar

- Teams kartına "Yeniden çalıştır" / "Çözüldü" butonları (insan onaylı aksiyon)
- Hafızada embedding tabanlı benzerlik (şu an anahtar kelime + imza)
- Airflow 3 yapılandırılmış loglarının daha iyi ayrıştırılması
- Claude API ile hız ve doğruluk karşılaştırması (şirket onayıyla)
- Değerlendirme setini gerçek hatalardan türetilmiş, anonim vakalarla büyütmek
