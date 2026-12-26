# Airflow Hata Teşhis Agent'ı

## Proje
Airflow'da hata alan task'ların logunu okuyup kök nedeni, kanıt satırlarını ve çözüm adımlarını
üreten, sonucu arayüzde, Outlook mailinde, Teams/Slack'te ya da markdown raporda gösteren bir LLM agent'ı. Şirket içi AI eğitimi bitirme projesi.
Ortam: şirket içi DWH/raporlama projesinin Airflow sunucusu (Docker, Airflow 2.9); PostgreSQL ve Trino'ya yükleme yapan DAG'lar.
Amaç, sınırlar ve başarı hedefi: `INTENT.md`. Plan ve durum: `PROGRESS.md`.

## Yapı
- `triage_agent/agent.py`: sistem prompt'u ve agent döngüsü (adım sınırı, zorunlu bitiş, kanıt doğrulama)
- `triage_agent/tools.py`: araçlar (hepsi salt okunur) ve `submit_diagnosis` JSON şeması
- `triage_agent/airflow_client.py`: Airflow 2 (/api/v1) ve 3 (/api/v2) REST istemcisi + `MockAirflowClient`
- `triage_agent/memory.py`: SQLite olay hafızası, hata imzası (fingerprint)
- `triage_agent/redact.py`: gizli bilgi maskeleme
- `triage_agent/service.py`: CLI ve arayüzün ortak akışı (bağlantı, durum, toplu teşhis, otomatik izleme); soru sormaz, programı kapatmaz
- `triage_agent/notify.py`, `mail.py`: bildirim kanalları; Outlook özet maili (klasik Outlook, pywin32)
- `triage_agent/evaluation.py`, `eval/`: sentetik vakalar, beklenen cevaplar ve sonuçlar
- `app.py`: Streamlit arayüzü (yalnızca localhost, bkz. `.streamlit/config.toml`)
- `triage_agent/providers/`: anthropic, openai uyumlu, scripted (test)
- `demo/scenarios/`: Airflow'suz demo için örnek loglar
- `airflow_integration/`: on_failure_callback ve kasıtlı hata üreten demo DAG

## Komutlar
- Test: `pytest -q` (API anahtarı gerektirmez, ScriptedProvider kullanır)
- Kurulum ve başlatma: `python baslat.py`; ortam hazırsa `streamlit run app.py`
- Yayın: uygulama internete açılmaz, kullanıcının bilgisayarında çalışır. Depo herkese açıktır; push'tan önce sır ve şirket verisi taranır
- Ölçüm: `python -m triage_agent eval` (yaklaşık 40 dk, Ollama gerekir); beklenen cevaplar sonuca göre değiştirilmez
- Mail denemesi: `python -m triage_agent mail-test` (gerçek mail gönderir)
- Demo: `python -m triage_agent demo --scenario hepsi`
- Şifre kaydetme (bir kez): `python -m triage_agent sifre-kaydet`
- Gerçek Airflow, istendiğinde: `son-hatalar --gun 7`, `triage --son`, `triage --sec N`

## Kurallar (değiştirme)
- Agent Airflow'da HİÇBİR ŞEYİ değiştiremez: retry, clear, state değişikliği, DAG pause yok. Sadece okur ve önerir.
- LLM'e giden her metin `redact()` içinden geçer. Yeni araç eklerken `Toolbox.run` üzerinden çıktı ver.
- Kullanıcıya dönük tüm metinler (prompt, rapor, CLI çıktısı) Türkçe.
- `.env`, şifre, token, gerçek şirket logu repoya commit edilmez. Demo loglarındaki şifreler sahtedir.
- Demo, test ve belgelerde müşteri/şirket adı, gerçek tablo adı, IP ya da e-posta kullanılmaz; örnekler genel finans/İK DWH'ı üzerinden yazılır.
- Her değişiklikten sonra `pytest -q` geçmeli; yeni davranış için test ekle.
- Kütüphane kullanmadan önce güncel belgesini oku. Değişiklikle birlikte README ve PROGRESS'i (ne, neden, ne ters gitti) güncelle.

## Sunucu / Airflow kuralları
- Hedef Airflow, şirket içi sunucunun bir kopyası (üretim değil). Agent kullanıcının bilgisayarında
  çalışır ve bu Airflow'un API'sine kullanıcının KENDİ hesabıyla bağlanır; ayrı kullanıcı oluşturma.
- Airflow şifresi asla .env'ye, koda, loga ya da commit'e yazılmaz; yalnızca `credentials.py` üzerinden
  işletim sisteminin şifre kasasından okunur. Şifreyi kullanıcıya sordurma, ekrana yazdırma.
- Airflow'a YAZMA yapan hiçbir API çağrısı ekleme ya da gönderme (POST/PATCH/DELETE; token alma hariç).
- Mevcut DAG'lara, connection'lara, değişkenlere dokunma, mevcut DAG tetikleme.
- `triage_demo` DAG'ını sunucuya koymak ya da tetiklemek gerekirse önce ne yapacağını söyle ve onay iste.
- Agent sürekli çalışmaz; kullanıcı istediğinde komutla ya da arayüzden çalıştırılır.
  İstisna: arayüzdeki "Otomatik izleme" anahtarı. Varsayılan kapalıdır, yalnızca arayüz açıkken çalışır; Airflow'u yine sadece okur.
