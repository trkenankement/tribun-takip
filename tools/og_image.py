"""Görselleri üretir: yalnızca yazı ve kulüplerin renkleri, arma ya da logo yok.

Pillow proje bağımlılığı değildir; görseller bir ad ya da renk değişince elle yeniden üretilip depoya eklenir:

    python tools/og_image.py besiktas   # docs/besiktas/og.png (bağlantı önizlemesi, 1200x630)
    python tools/og_image.py home       # docs/og.png (ana sayfanın bağlantı önizlemesi, 1200x630)
    python tools/og_image.py banner     # .github/banner.png (README başlığı, 1280x320)

Yazı tipi Türkçe harfleri (ş, ğ, İ) içermelidir; varsayılan DejaVu Sans'tır.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from club_calendar.club import CLUBS, Club, get_club  # noqa: E402
from club_calendar.site import HOME_TITLE  # noqa: E402

WIDTH, HEIGHT = 1200, 630
BACKGROUND, TEXT, MUTED = "#12151C", "#FFFFFF", "#AEB6C4"
DEFAULT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
DEFAULT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def render(club: Club, bold: str, regular: str) -> Image.Image:
    theme = club.theme
    image = Image.new("RGB", (WIDTH, HEIGHT), theme.accent)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH, 18), fill=theme.highlight)
    left = 80
    draw.text((left, 140), club.name, font=ImageFont.truetype(bold, 104), fill=theme.on_accent)
    draw.text((left, 268), "Maç Takvimi", font=ImageFont.truetype(bold, 72), fill=theme.on_accent)
    body = ImageFont.truetype(regular, 38)
    draw.text((left, 382), "Futbol ve basketbol maçları takviminizde,", font=body, fill=theme.on_accent)
    draw.text((left, 432), "her gün otomatik güncellenir.", font=body, fill=theme.on_accent)
    draw.text((left, 540), "Resmî olmayan taraftar takvimi", font=ImageFont.truetype(regular, 30), fill=theme.on_accent)
    return image


def render_home(width: int, height: int, bold: str, regular: str) -> Image.Image:
    """Solda ad ve açıklama, sağda her kulüp için iki renkli eğik bir şerit."""
    scale = 2  # eğik kenarlar yumuşak çıksın diye iki kat büyük çizilip küçültülür
    w, h = width * scale, height * scale
    image = Image.new("RGB", (w, h), BACKGROUND)
    draw = ImageDraw.Draw(image)
    band, gap, lean = int(w * 0.075), int(w * 0.016), int(h * 0.28)
    left = w - len(CLUBS) * (band + gap) - lean - int(w * 0.02)
    for index, club in enumerate(CLUBS.values()):
        x = left + index * (band + gap)
        first, second = ("#000000", "#FFFFFF") if club.key == "besiktas" else (club.theme.accent, club.theme.highlight)
        for start, end, colour in ((0, band // 2, first), (band // 2, band, second)):
            draw.polygon([(x + start + lean, 0), (x + end + lean, 0), (x + end, h), (x + start, h)], fill=colour)
    margin, title, line = int(w * 0.055), int(h * 0.2), int(h * 0.078)
    if height > width // 3:  # önizleme görseli daha yüksektir; yazı genişliğe göre ölçeklenir
        title, line = int(h * 0.125), int(h * 0.05)
    names = " · ".join(club.name for club in CLUBS.values())
    top = (h - title - 3 * line - int(h * 0.07)) // 2
    draw.text((margin, top), HOME_TITLE, font=ImageFont.truetype(bold, title), fill=TEXT)
    small = ImageFont.truetype(regular, line)
    draw.text((margin, top + title + int(h * 0.07)), names, font=small, fill=TEXT)
    draw.text((margin, top + title + int(h * 0.07) + int(line * 1.6)), "Futbol ve basketbol maçları takviminizde", font=small, fill=MUTED)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", choices=[*sorted(CLUBS), "home", "banner"])
    parser.add_argument("--out", type=Path, help="çıktı dosyası (varsayılan: yukarıdaki yollar)")
    parser.add_argument("--font", default=DEFAULT_BOLD, help="kalın yazı tipi (.ttf ya da .otf)")
    parser.add_argument("--regular-font", default=DEFAULT_REGULAR, help="normal yazı tipi (.ttf ya da .otf)")
    args = parser.parse_args()
    fonts = (args.font, args.regular_font)
    if args.target == "home":
        out, image = ROOT / "docs" / "og.png", render_home(WIDTH, HEIGHT, *fonts)
    elif args.target == "banner":
        out, image = ROOT / ".github" / "banner.png", render_home(1280, 320, *fonts)
    else:
        out, image = ROOT / "docs" / args.target / "og.png", render(get_club(args.target), *fonts)
    out = args.out or out
    image.save(out, optimize=True)
    print(f"{out} yazıldı")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
