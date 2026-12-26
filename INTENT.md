# INTENT

## Kimin için

Şirket içi DWH/raporlama projesinin Airflow'unu işleten, ingestion işlerini yapan veri mühendisleri için.

## Sorun

Bir DAG hata aldığında tablolara veri yüklenmiyor. Hatayı elle düzeltip DAG'ı tekrar çalıştırmam gerekiyor.
Üstelik hata aldığını ancak DAG'ı elle başlatıp bekledikten sonra fark edebiliyorum.

Kolay bir hata 5-10 dakikamı alıyor; büyük bir hata tahminen yarım saati geçebiliyor.
Beni bu projeye iten de bu oldu: hataları elle ayıklamak ve çözüm yolunu elle aramak.

## Ne yapmasını istiyorum

DAG'lar otomatik çalışmaya başladığında, ingestion'ı yapan kişi hata olduğunda uyarılsın, hatanın yerini aramakla
uğraşmadan düzeltmeye geçebilsin.

Agent hata alan task'ı bulur, logu okur, hatanın geçtiği satırları gösterir, kök nedeni ve çözüm adımlarını yazar.

## Neden logu bir sohbet aracına yapıştırmak yetmiyor

Amaç yalnızca logu kopyalayıp çözüm almak değil. Asıl verimlilik, hatanın varlığını haber vermekten ve logda
hata alan kısmı nokta atışı göstermekten geliyor. Kopyala-yapıştır için önce hatayı fark etmiş ve doğru logu bulmuş olmak gerekir.

## Sınırlar

Agent, hata alan DAG'ı kendi çözüm yollarıyla otomatik düzeltmemeli. Görevi kullanıcıya yardım etmek;
tüm karar mekanizması kullanıcıda kalmalı.

Bu yüzden agent Airflow'da yalnızca okur: DAG tetiklemez, task'ı yeniden çalıştırmaz, durum değiştirmez.
"Yeniden dene" bir öneridir, uygulayan kullanıcıdır.

## Başarı ölçütü

1. Listeye gelen hata gerçekten olmuş bir hata olmalı.
2. Agent'ın logda gösterdiği yer, hatanın gerçek kaynağı olmalı.

Hedef: 10 test vakasının en az 8'inde doğru log satırını göstermesi. Bu hedef ölçümden önce konuldu.

## Bu teslimin kapsamı ve sonrası

Bu bir demo teslimi; agent yerel bir LLM ile çalışıyor. Veri bilgisayardan çıkmıyor, karşılığında teşhis yavaş.
Otomatik izleme de yalnızca arayüz açıkken çalışıyor.

Projenin devamında Claude API kullanılarak hız ve verimlilikte ciddi bir artış hedefleniyor.
O zaman loglar dışarı gideceği için önce şirket onayı gerekir.
