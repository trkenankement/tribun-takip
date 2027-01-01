# Katkı / Contributing

- Kalıcı dallar: `main` ve `dev`. Kod değişiklikleri dev üzerinde hazırlanır; test ve inceleme sonrası main'e PR ile alınır.
- Maç güncelleme iş akışı doğrulanmış takvim verisini main'e otomatik işler. Kod, iş akışı ve bağımlılık değişiklikleri bu otomasyona ait değildir.
- Abonelik adresleri, etkinlik UID değerleri ve eski etkinliğin revizyon bilgisi korunmalıdır. Kaynaklar için çevrimdışı test örnekleri kullanılır.
- Hata ve öneriler için GitHub issue formlarını; değişiklikler için PR şablonunu kullanın. Güvenlik bildirimi için [SECURITY.md](SECURITY.md).
- Sürüm etiketi `YIL.SIRA` biçiminde iki basamaklı sıra kullanır: `2027.01`, `2027.02`. Başında v yoktur. Otomatik takvim güncellemeleri sürümü artırmaz. Python paket yöneticisi aynı sürümü `2027.1` olarak normalleştirebilir.
- Sürümü hazırlarken `pyproject.toml`, `src/club_calendar/__init__.py` ve `CHANGELOG.md` birlikte güncellenir. CI ve kod incelemesini tamamladıktan sonra main üzerinde **Release** iş akışını elle başlatın.

## Testler

```bash
python -m pip install --require-hashes -r requirements-lock.txt
python -m pip install --no-deps --no-build-isolation -e .
python -m pytest
ruff check src tests scripts tools
bandit -r src scripts -q
```

CI Python 3.11, 3.12 ve 3.13 üzerinde çalışır. Takvim güncellemeleri mevcut etkinlik kimliklerini korur; bir kaynak geçici olarak çalışmazsa önceki sağlam takvim korunur.

## Geri dönüş

Kararlı sürüme dönmek gerekirse önce güncel `docs/` içeriğinin yedeğini alın. İlgili kod değişikliklerini yeni bir PR ile geri alın; canlı takvimleri eski sürümdeki dosyalarla ezmeyin. Abonelik adresleri ve etkinlik kimlikleri aynı kalmalıdır.
