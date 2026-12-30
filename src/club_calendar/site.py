"""Web sitesi (GitHub Pages): her kulübün abonelik sayfası ve kulüpleri listeleyen ana sayfa."""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from html import escape, unescape
from urllib.parse import quote

from .club import CLUBS, NEUTRAL_THEME, SITE_URL, Club, Theme
from .feeds import feeds_for
from .ics import SPORT_ICONS
from .models import MATCH_DURATION, SPORT_LABELS, TURKEY_TZ, Match

UPCOMING_LIMIT = 10
HOME_UPCOMING_LIMIT = 2  # ana sayfada kulüp başına
REPO_URL = "https://github.com/trkenankement/tribun-takvimi"
STALE_AFTER_HOURS = 36  # son kontrol bundan eskiyse sayfa "güncel olmayabilir" uyarısı gösterir
WEEKDAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")

CSS = """
:root{--bg:#fff;--fg:#111;--muted:#666;--line:#e3e3e3;--card:#f7f7f7;--btn-bg:#111;--btn-fg:#fff;--warn:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#0e0e0e;--fg:#f2f2f2;--muted:#a0a0a0;--line:#2a2a2a;--card:#171717;--btn-bg:#f2f2f2;--btn-fg:#111;--warn:#ff8a80}}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{margin:0;overflow-wrap:break-word;border-top:6px solid var(--btn-bg);box-shadow:inset 0 3px var(--accent-2);background:var(--bg);color:var(--fg);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main,footer{max-width:760px;margin:0 auto;padding:32px 16px 0}
footer{padding-bottom:48px;margin-top:1.5rem;border-top:1px solid var(--line)}
details.howto{margin-top:1rem}
details>summary{cursor:pointer;font-weight:600}
h1{font-size:1.8rem;margin:0}
.subtitle{margin:0 0 .8rem;color:var(--muted);font-weight:600}
h2{font-size:1.15rem;margin:2rem 0 .6rem}
h3{margin:0;font-size:1.05rem}
h2.club{margin:0 0 .7rem;font-size:1.15rem}
a{color:inherit}
.feed{border:1px solid var(--line);background:var(--card);border-radius:12px;padding:14px 16px;margin:12px 0;scroll-margin-top:12px}
.feed .coverage{margin:.15rem 0 .8rem;color:var(--muted);font-size:.9rem}
.btn{display:inline-flex;align-items:center;justify-content:center;box-sizing:border-box;min-height:44px;padding:9px 14px;text-align:center;border-radius:10px;background:var(--btn-bg);color:var(--btn-fg);text-decoration:none;font-weight:600}
.actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px}
.badge{display:inline-block;margin-left:.4rem;padding:0 .5rem;border:1px solid currentColor;border-radius:999px;font-size:.75rem;font-weight:600;vertical-align:middle}
details>summary{padding:10px 0}
details.more{margin:.3rem 0 -10px}
details.more>summary{font-weight:400;font-size:.9rem;color:var(--muted)}
.alt{display:flex;flex-wrap:wrap;gap:0 1.1rem;margin:0;font-size:.95rem}
.alt a,.alt button,a.dl{display:inline-flex;align-items:center;min-height:44px}
button.link{border:0;padding:0;background:none;color:inherit;font:inherit;text-decoration:underline;cursor:pointer}
.status{display:block;min-height:1.2em;font-size:.9rem;font-weight:600}
[data-platform="android"] .for-apple,[data-platform="apple"] .for-google{display:none}
ul.how{margin:.2rem 0 .6rem;padding-left:1.2rem}
.how li{margin:.35rem 0}
button:focus-visible,a:focus-visible{outline:3px solid currentColor;outline-offset:2px}
summary:focus-visible{outline:3px solid currentColor;outline-offset:2px}
.btn:focus-visible{outline-color:var(--fg)}
code{display:block;margin:.2rem 0 14px;padding:8px 10px;border-radius:8px;background:var(--bg);border:1px solid var(--line);font-size:.85rem;word-break:break-all}
ul.matches{list-style:none;margin:0;padding:0}
.matches li{padding:10px 0;border-bottom:1px solid var(--line)}
.when{font-weight:600}
.teams{font-size:1.05rem}
.meta,.muted{color:var(--muted);font-size:.9rem}
.warn{margin:1rem 0;padding:10px 12px;border:1px solid var(--warn);border-radius:10px;color:var(--warn);font-weight:600}
.feed ul.matches{margin:0 0 .9rem}
.feed .matches li:first-child{padding-top:0}
nav{margin:0 0 .8rem;font-size:.9rem}
nav a{display:inline-flex;align-items:center;min-height:44px}
@media (max-width:600px){
main,footer{padding:18px 16px 0}
footer{padding-bottom:32px}
nav{margin:-10px 0 0}
h1{font-size:1.55rem;line-height:1.25}
h2{margin:1.6rem 0 .5rem}
.feed{padding:14px}
.actions{display:grid;grid-template-columns:1fr;gap:8px}
.actions.kinds{grid-template-columns:repeat(3,1fr)}
.kinds .btn{padding:9px 4px;font-size:.92rem}
.matches li{padding:12px 0}
}
"""

SCRIPT = """
const ua = navigator.userAgent;
const platform = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? 'apple'
  : /Android/.test(ua) ? 'android' : 'other';
document.documentElement.dataset.platform = platform;
if (platform === 'android') document.getElementById('nasil').open = true; // Android'de ek adımlar gerekir
for (const a of document.querySelectorAll('[data-feed]')) {
  const url = new URL(a.dataset.feed, location.href);
  a.href = 'webcal://' + url.host + url.pathname;
}
for (const a of document.querySelectorAll('[data-google]')) {
  const url = new URL(a.dataset.google, location.href);
  a.href = 'https://calendar.google.com/calendar/r?cid=webcal://' + url.host + url.pathname;
}
for (const a of document.querySelectorAll('[data-outlook]')) {
  const url = new URL(a.dataset.outlook, location.href);
  a.href = 'https://outlook.live.com/calendar/0/addfromweb?url=' + encodeURIComponent(url.href) +
    '&name=' + encodeURIComponent(a.dataset.name);
}
for (const c of document.querySelectorAll('[data-url]')) {
  c.textContent = new URL(c.dataset.url, location.href).href;
}
const checked = document.getElementById('checked');
fetch('last_check.txt', { cache: 'no-store' })
  .then(r => (r.ok ? r.text() : Promise.reject(new Error(r.status))))
  .then(text => {
    const when = new Date(text.trim()); // ISO 8601, saat farkı dosyada yazılı
    if (Number.isNaN(when.getTime())) { checked.textContent = text.trim(); return; }
    checked.textContent = when.toLocaleString('tr-TR', {
      timeZone: 'Europe/Istanbul', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
    }) + ' (TS\\u0130)';
    const hours = (Date.now() - when.getTime()) / 36e5;
    if (hours > __STALE_AFTER_HOURS__) {
      const warn = document.getElementById('stale');
      warn.textContent = '\\u26a0 Son kontrol ' + Math.floor(hours / 24) + ' g\\u00fcn \\u00f6nce yap\\u0131ld\\u0131; ' +
        'otomatik g\\u00fcncelleme \\u00e7al\\u0131\\u015fm\\u0131yor olabilir, takvim g\\u00fcncel olmayabilir.';
      warn.hidden = false;
    }
  })
  .catch(() => { checked.textContent = 'bilinmiyor'; });
// Kopyalama sonucu düğmenin yanındaki aria-live öğesinde duyurulur.
const copyText = (text, status, failure) => {
  status.textContent = '';
  return Promise.resolve()
    .then(() => navigator.clipboard.writeText(text))
    .then(() => { status.textContent = 'Kopyaland\\u0131'; }, () => { status.textContent = failure; });
};
for (const b of document.querySelectorAll('[data-copy]')) {
  b.addEventListener('click', () => copyText(new URL(b.dataset.copy, location.href).href,
    document.getElementById(b.dataset.status), 'Kopyalanamad\\u0131; ba\\u011flant\\u0131y\\u0131 a\\u015fa\\u011f\\u0131dan se\\u00e7ip kopyalay\\u0131n'));
}
""".replace("__STALE_AFTER_HOURS__", str(STALE_AFTER_HOURS))


def _csp_hash(inline_source: str) -> str:
    digest = hashlib.sha256(inline_source.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def page_style(club: Club) -> str:
    """Ortak stil ve kulübün vurgu rengi; renkler Theme'de #RRGGBB olarak doğrulanmıştır."""
    return CSS + _theme_rules(club.theme)


def _theme_rules(theme: Theme) -> str:
    return (
        f":root{{--btn-bg:{theme.accent};--btn-fg:{theme.on_accent};--accent-2:{theme.highlight}}}\n"
        + f"@media (prefers-color-scheme:dark){{:root{{--btn-bg:{theme.dark_accent};--btn-fg:{theme.dark_on_accent}}}}}\n"
    )


def content_security_policy(style: str) -> str:
    """Satır içi betik ve stil yalnızca kendi özet değerleriyle çalışır; dışarıdan hiçbir şey yüklenmez."""
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src {_csp_hash(SCRIPT)}",
            f"style-src {_csp_hash(style)}",
            "img-src data:",  # yalnızca satır içi SVG simge (favicon)
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )


# Satır içi SVG emoji simgesi: ayrı dosya ya da dış kaynak gerektirmez.
FAVICON = "data:image/svg+xml," + quote(
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>\U0001f4c5</text></svg>",
    safe="/:=' .",
)
OG_IMAGE = "og.png"  # 1200x630, yalnızca yazı ve kulüp rengi (tools/og_image.py üretir)


def _share_tags(club: Club) -> str:
    """Bağlantı önizlemesi ve canonical etiketleri."""
    url = escape(club.pages_url)
    return (
        f'<link rel="canonical" href="{url}">\n'
        f'<meta property="og:url" content="{url}">\n'
        f'<meta property="og:image" content="{url}{OG_IMAGE}">\n'
        '<meta property="og:image:width" content="1200">\n'
        '<meta property="og:image:height" content="630">\n'
        f'<meta property="og:image:alt" content="{escape(club.name)} Maç Takvimi: resmî olmayan taraftar takvimi">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
    )


def upcoming(matches: list[Match], now: datetime) -> list[Match]:
    """Henüz bitmemiş maçları tarih sırasıyla döndürür."""
    today = now.astimezone(TURKEY_TZ).date()
    result = []
    for match in sorted(matches, key=lambda m: m.sort_key):
        over = match.start + MATCH_DURATION[match.sport] <= now if match.time_confirmed else match.day < today
        if not over:
            result.append(match)
    return result[:UPCOMING_LIMIT]


def format_when(match: Match) -> str:
    day = match.day
    text = f"{day.day} {MONTHS[day.month - 1]} {WEEKDAYS[day.weekday()]}"  # ör. "10 Aralık Perşembe"
    if match.time_confirmed:
        return f"{text} · {match.start.astimezone(TURKEY_TZ):%H:%M}"
    return f"{text} · gün ve saat kesinleşmedi"


def _match_item(match: Match) -> str:
    meta = " · ".join(p for p in (SPORT_LABELS[match.sport], match.competition, match.round_label, match.venue) if p)
    return (
        f'<li><div class="when">{escape(format_when(match))}</div>'
        f'<div class="teams"><span aria-hidden="true">{SPORT_ICONS[match.sport]}</span> '
        f'{escape(match.home)} - {escape(match.away)}</div>'
        f'<div class="meta">{escape(meta)}</div></li>'
    )


_STALE_SINCE = re.compile(r'<li data-stale="([^"<>]+)" data-since="([0-9]{4}-[0-9]{2}-[0-9]{2})">')


def stale_since(page: str) -> dict[str, date]:
    """Yayındaki sayfada yenilenemediği yazan müsabakalar ve ilk okunamadıkları gün."""
    return {unescape(label): date.fromisoformat(day) for label, day in _STALE_SINCE.findall(page)}


def _stale_notice(stale: Mapping[str, date]) -> str:
    if not stale:
        return ""
    items = "\n".join(
        f'<li data-stale="{escape(label)}" data-since="{since.isoformat()}">{escape(label)}: '
        f"{since.day} {MONTHS[since.month - 1]} {since.year} tarihinden beri</li>"
        for label, since in stale.items()
    )
    return (
        '<div class="muted" id="stale-sources"><p>Kaynağı okunamadığı için yenilenemeyen maçlar '
        f"(yeni maç, saat ve sonuçlar eksik olabilir):</p>\n<ul>\n{items}\n</ul></div>\n"
    )


def _feed_card(feed) -> str:
    # Betik cihazı tanır: iPhone/iPad/Mac'te Apple, Android'de Google düğmesi öne çıkar; bilgisayarda ikisi de görünür.
    # Katlanan bölüm her cihazda tüm seçenekleri sunar. Betik çalışmazsa bağlantılar dosyanın kendisine gider.
    file, name = feed.filename, escape(feed.calendar_name)
    badge = ' <span class="badge">Önerilen</span>' if feed.recommended else ""
    new_tab = 'target="_blank" rel="noopener noreferrer"'
    return (
        f'<section class="feed" id="{feed.slug}"><h3>{escape(feed.label)}{badge}</h3>'
        f'<p class="coverage">{escape(feed.coverage)}.</p>'
        '<div class="actions">'
        f'<a class="btn for-apple" data-feed="{file}" href="{file}">Apple Takvim\'e ekle</a>'
        f'<a class="btn for-google" data-google="{file}" href="{file}" {new_tab}>Google Takvim\'e ekle</a>'
        '</div>'
        '<details class="more"><summary>Diğer takvimler ve bağlantı</summary>'
        f'<p class="alt"><a data-google="{file}" href="{file}" {new_tab} aria-label="Google Takvim\'e ekle">Google</a> '
        f'<a data-feed="{file}" href="{file}" aria-label="Apple Takvim\'e ekle">Apple</a> '
        f'<a data-outlook="{file}" data-name="{name}" href="{file}" {new_tab} aria-label="Outlook\'a ekle">Outlook</a> '
        f'<button type="button" class="link" data-copy="{file}" data-status="copied-{feed.slug}">Bağlantıyı kopyala</button> '
        f'<a class="dl" href="{file}" download>.ics indir</a></p>'
        f'<span class="status" id="copied-{feed.slug}" role="status" aria-live="polite"></span>'
        f'<code data-url="{file}">{file}</code></details></section>'
    )


def _how_to_subscribe() -> str:
    return """<ul class="how muted">
<li class="for-apple"><strong>iPhone, iPad, Mac:</strong> "Apple Takvim'e ekle" düğmesi takvimi doğrudan Apple Takvim'e ekler.</li>
<li class="for-google"><strong>Android:</strong> Düğme Google Takvim'i tarayıcıda açar, "Ekle"ye dokunun. Sayfa açılmazsa tarayıcı menüsünden "Masaüstü sitesi"ni seçin. Maçlar telefonda görünmüyorsa Google Takvim uygulamasında Ayarlar &gt; takvim adı &gt; "Senkronize et"i açın. Google saat değişikliklerini birkaç saat gecikmeyle gösterebilir.</li>
<li><strong>Outlook:</strong> Kartın altındaki "Diğer takvimler ve bağlantı" bölümünü açın. "Outlook" kişisel Outlook.com hesapları içindir. İş veya okul hesabında outlook.office.com/calendar/0/addfromweb?url=… adresini kullanın ya da kopyaladığınız bağlantıyı Outlook'ta "Takvim ekle" bölümünde web'den abone olma seçeneğine yapıştırın.</li>
<li><strong>Diğer takvimler:</strong> Aynı bölümde "Bağlantıyı kopyala" ile adresi alın ve takviminizin "URL ile takvim ekle" seçeneğine yapıştırın.</li>
<li><strong>Bildirim almak için:</strong> iPhone'da Ayarlar &gt; Takvim &gt; Varsayılan Uyarı Saatleri, Google Takvim'de takvim ayarlarından "Etkinlik bildirimleri"ni ayarlayın.</li>
<li><strong>.ics indir:</strong> maçları yalnızca bir kez ekler, sonradan güncellenmez.</li>
</ul>"""


def _stars_text(stars: int | None) -> str:
    # Yalnızca altbilgide; henüz yıldız yoksa hiç yazılmaz.
    return f'<span id="stats"> · GitHub\'da <strong>{stars}</strong> yıldız</span>' if stars else ""


def _organisations(club: Club) -> list[str]:
    """Verisi kullanılan kuruluşlar (EuroLeague yalnızca orada oynayan kulüplerde)."""
    return ["TFF", "UEFA", *(["EuroLeague"] if club.euroleague_code else []), "TBF", "beIN SPORTS"]


def _join(names: list[str]) -> str:
    return f"{', '.join(names[:-1])} ve {names[-1]}"


def _sources_text(club: Club) -> str:
    return _join([name + (" Basketball" if name == "EuroLeague" else "") for name in _organisations(club)])


def _unofficial_notice(club: Club) -> str:
    return (
        f"Bu site bağımsız bir taraftar projesidir; {_join([escape(club.name), *_organisations(club)])} "
        "ile resmî bir bağlantısı yoktur."
    )


def render_index(
    matches: list[Match], now: datetime, club: Club, stars: int | None = None,
    stale: Mapping[str, date] | None = None,
) -> str:
    feeds = "\n".join(_feed_card(feed) for feed in feeds_for(club))
    coming = upcoming(matches, now)
    items = "\n".join(_match_item(m) for m in coming) or "<li>Yaklaşan maç bulunamadı.</li>"
    name = escape(club.name)
    title = f"{name} Maç Takvimi"
    summary = f"{name} erkek futbol ve basketbol maçları için her gün otomatik güncellenen takvim aboneliği."
    style = page_style(club)
    return f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{content_security_policy(style)}">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="{club.theme.accent}">
<title>{title}</title>
<meta name="description" content="{summary}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{summary}">
<meta property="og:type" content="website">
<meta property="og:locale" content="tr_TR">
{_share_tags(club)}<link rel="icon" href="{FAVICON}">
<style>{style}</style>
</head>
<body>
<main>
<nav><a href="../">← Tüm takımlar</a></nav>
<h1>{title}</h1>
<p class="subtitle">Resmî olmayan taraftar takvimi</p>
<p>Erkek A takım futbol ve basketbol maçları. Takvim günde dört kez otomatik güncellenir; bir kez abone olmanız yeterli.</p>
<p id="stale" class="warn" role="alert" hidden></p>
<h2>Takvime abone ol</h2>
<p class="pick">Yalnızca birini seçin; "Tüm maçlar" futbol ve basketbolu birlikte içerir.</p>
{feeds}
<details class="howto" id="nasil">
<summary>Nasıl abone olunur?</summary>
{_how_to_subscribe()}
</details>
<h2>Sıradaki maçlar</h2>
<p class="muted">Saatler Türkiye saatidir (TSİ).</p>
<ul class="matches">
{items}
</ul>
<p class="muted">Günü ve saati henüz kesinleşmeyen maçlar takviminizde tahmini bir günde "tüm gün" olarak görünür; kesinleşince kendiliğinden güncellenir.</p>
{_stale_notice(stale or {})}</main>
<footer>
<p class="muted">Son kontrol: <span id="checked">yükleniyor…</span></p>
<p class="muted">Kaynaklar: {_sources_text(club)}. <a id="repo" href="{REPO_URL}" rel="noopener noreferrer">Kaynak kod (GitHub)</a>{_stars_text(stars)}</p>
<p class="muted" id="unofficial">{_unofficial_notice(club)}</p>
</footer>
<script>{SCRIPT}</script>
</body>
</html>
"""


HOME_TITLE = "Tribün Takvimi"


def home_style() -> str:
    """Ana sayfa: ortak stil, nötr renkler ve her kulübün düğmesinde kendi rengi."""
    buttons = "".join(
        f".btn.{club.key}{{background:{club.theme.accent};color:{club.theme.on_accent};border:1px solid {club.theme.highlight}}}\n"
        for club in CLUBS.values()
    )
    return CSS + _theme_rules(NEUTRAL_THEME) + buttons


def _home_policy(style: str) -> str:
    """Ana sayfada betik yoktur; yalnızca kendi satır içi stili ve simgesi yüklenir."""
    return f"default-src 'none'; style-src {_csp_hash(style)}; img-src data:; base-uri 'none'; form-action 'none'"


def render_home(matches: Mapping[str, Sequence[Match]], now: datetime) -> str:
    """Kulüpleri ve sıradaki maçlarını gösteren ana sayfa (docs/index.html). `matches`: kulüp anahtarı -> maçları."""
    def next_matches(key: str) -> str:
        items = "\n".join(_match_item(m) for m in upcoming(list(matches.get(key, ())), now)[:HOME_UPCOMING_LIMIT])
        return f'\n<ul class="matches">\n{items}\n</ul>' if items else ""

    cards = "\n".join(
        f'<section class="feed"><h2 class="club"><a href="{club.key}/">{escape(club.name)}</a></h2>{next_matches(club.key)}<div class="actions kinds">'
        + "".join(
            f'<a class="btn {club.key}" href="{club.key}/#{feed.slug}" aria-label="{escape(feed.calendar_name)}">{escape(feed.label)}</a>'
            for feed in feeds_for(club)
        )
        + "</div></section>"
        for club in CLUBS.values()
    )
    names = _join([club.name for club in CLUBS.values()])
    summary = escape(f"{names} erkek futbol ve basketbol maçları için her gün otomatik güncellenen takvim abonelikleri.")
    notice = escape(_join([*(club.name for club in CLUBS.values()), "TFF", "UEFA", "EuroLeague", "TBF", "beIN SPORTS"]))
    style = home_style()
    return f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{_home_policy(style)}">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="{NEUTRAL_THEME.accent}">
<title>{HOME_TITLE}</title>
<meta name="description" content="{summary}">
<link rel="canonical" href="{SITE_URL}">
<meta property="og:url" content="{SITE_URL}">
<meta property="og:title" content="{HOME_TITLE}">
<meta property="og:description" content="{summary}">
<meta property="og:type" content="website">
<meta property="og:locale" content="tr_TR">
<meta property="og:image" content="{SITE_URL}{OG_IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{HOME_TITLE}: {escape(names)}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{FAVICON}">
<style>{style}</style>
</head>
<body>
<main>
<h1>{HOME_TITLE}</h1>
<p class="subtitle">Resmî olmayan taraftar takvimi</p>
<p>Takımınızı seçin, takvime bir kez abone olun. Yeni maçlar, saat değişiklikleri ve sonuçlar takviminize kendiliğinden gelir.</p>
<p class="muted">Saatler Türkiye saatidir (TSİ).</p>
{cards}
</main>
<footer>
<p class="muted">Bu site bağımsız bir taraftar projesidir; {notice} ile resmî bir bağlantısı yoktur.</p>
<p class="muted"><a href="{REPO_URL}" rel="noopener noreferrer">Kaynak kod (GitHub)</a></p>
</footer>
</body>
</html>
"""
