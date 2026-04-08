# GEO-Structured-Data-Inspector

Bu repo, farklı AI Bot User-Agent'leri ile bir sayfayı çekip botların görebildiği structured data işaretlemelerini raporlamak için oluşturuldu.

## CLI Tool

`structured_data_bot_inspector.py` script'i:

- Verilen URL'leri `curl` ile çeker.
- Her URL için birden fazla bot User-Agent simüle eder.
- Structured data formatlarını tespit eder:
  - **JSON-LD** (`<script type="application/ld+json">`)
  - **Microdata** (`itemscope`, `itemtype`, `itemprop`)
  - **RDFa** (`typeof`, `property`, `vocab`, `about`, `resource`, `prefix`, `rel`, `rev`)
- Çıktıyı text veya JSON olarak verir.

## Kullanım

### 1) Varsayılan botlarla çalıştırma

```bash
python3 structured_data_bot_inspector.py https://example.com
```

### 2) Sadece belirli botlarla çalıştırma

```bash
python3 structured_data_bot_inspector.py https://example.com --bots gptbot googlebot
```

### 3) Kendi bot listeni kullanma

`bots.json`:

```json
{
  "mybot": "Mozilla/5.0 (compatible; MyBot/1.0; +https://mybot.example)",
  "anotherbot": "Mozilla/5.0 (compatible; AnotherBot/2.0; +https://another.example)"
}
```

Komut:

```bash
python3 structured_data_bot_inspector.py https://example.com --bots-file bots.json
```

### 4) JSON çıktı alma

```bash
python3 structured_data_bot_inspector.py https://example.com --output json
```

## Notlar

- Bu yaklaşım, botların erişebildiği içeriğin User-Agent davranışına göre farklarını görmeyi kolaylaştırır.
- Sunucu tarafı bot engellemesi, JavaScript rendering farkları ve geo/permission bazlı response davranışları sonuçları etkileyebilir.
