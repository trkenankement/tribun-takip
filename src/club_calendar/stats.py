"""GitHub'daki yıldız sayısı; kulüp sayfalarının altında gösterilir.

İş akışı değeri GitHub'dan alıp `docs/stats.json` dosyasına yazar. Takvim aboneleri sayılamaz: Google, Apple ve Outlook
takvimi kendi sunucularından çeker, GitHub Pages de erişim kaydı vermez.
"""

from __future__ import annotations

import json
from pathlib import Path


def load_stars(path: Path) -> int | None:
    """`stats.json` dosyasındaki yıldız sayısı; dosya yoksa ya da geçersizse None (sayfada sayı gösterilmez)."""
    try:
        stars = json.loads(path.read_text(encoding="utf-8"))["stars"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # bool ve float de kabul edilmez: sayfaya yalnızca gerçek, negatif olmayan bir tam sayı girer
    return stars if type(stars) is int and stars >= 0 else None
