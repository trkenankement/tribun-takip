"""RFC 5545 (iCalendar) uyumlu ICS üretimi."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .club import Club
from .models import BASKETBALL, FOOTBALL, MATCH_DURATION, SOURCE_LABELS, SPORT_LABELS, Match

TIMEZONE_ID = "Europe/Istanbul"
CRLF = "\r\n"
# RFC 5545 TEXT içinde yasak olan denetim karakterleri (sekme ve satır sonları hariç).
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Unicode satır ayırıcıları (NEL, LINE/PARAGRAPH SEPARATOR): bazı okuyucular bunlarda satırı böler.
_UNICODE_LINE_BREAKS = re.compile("[\x85\u2028\u2029]")
# Takvimde futbol ile basketbol bir bakışta ayrılsın diye başlığın başına konan işaret (web sayfası da kullanır).
SPORT_ICONS = {FOOTBALL: "\u26bd", BASKETBALL: "\U0001f3c0"}


def escape_text(value: str) -> str:
    """TEXT değerini RFC 5545'e göre kaçışlar; kaynaktan gelen veri yeni bir özellik ekleyemez."""
    value = _UNICODE_LINE_BREAKS.sub("\n", _CONTROL_CHARS.sub("", value))
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
    )


def fold_line(line: str) -> str:
    """Satırları 75 oktette katlar (karakterde değil); UTF-8 dizilerini asla bölmez."""
    if len(line.encode("utf-8")) <= 75:
        return line
    chunks: list[str] = []
    current: list[str] = []
    size, limit = 0, 75
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > limit:
            chunks.append("".join(current))
            current, size, limit = [], 0, 74  # devam satırı bir boşlukla başlar
        current.append(char)
        size += width
    chunks.append("".join(current))
    return (CRLF + " ").join(chunks)


def summary(match: Match) -> str:
    """Etkinlik başlığı, ör. "⚽ Ev sahibi - Deplasman"; UID'ye dokunmaz, yalnızca görünen başlıktır."""
    return f"{SPORT_ICONS[match.sport]} {match.home} - {match.away}"


def summary_teams(text: str) -> tuple[str, str] | None:
    """`summary` çıktısından (ev sahibi, deplasman) okur."""
    icon, _, teams = text.partition(" ")
    home, sep, away = teams.partition(" - ")
    return (home, away) if icon in SPORT_ICONS.values() and sep and home and away else None


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _description(match: Match) -> str:
    lines = [" · ".join(p for p in (SPORT_LABELS[match.sport], match.competition, match.round_label) if p)]
    if match.result:
        lines.append(f"Sonuç: {match.result}")
    if match.broadcast:
        lines.append(f"Yayın: {match.broadcast}")
    if not match.time_confirmed:
        lines.append(
            # Kaynaklar saati belli olmayan turu tek bir yer tutucu güne (futbolda pazar, basketbolda cumartesi)
            # yazar; maç o haftanın cuma-pazartesi arasındaki herhangi bir gününde oynanabilir.
            "Maç günü ve saati henüz kesinleşmedi; takvimde tahmini bir günde tüm gün etkinliği olarak görünür. "
            "Kesinleşince etkinlik otomatik güncellenir."
        )
    source = SOURCE_LABELS.get(match.source, match.source)
    lines.append(f"Kaynak: {source}" + (f" — {match.info_url}" if match.info_url else ""))
    return "\n".join(lines)


def event_lines(match: Match, stamp: str, club: Club) -> list[str]:
    categories = ",".join(escape_text(c) for c in (club.name, SPORT_LABELS[match.sport], match.competition))
    lines = [
        "BEGIN:VEVENT",
        f"UID:{match.uid}@{club.uid_domain}",
        f"DTSTAMP:{stamp}",
        f"SUMMARY:{escape_text(summary(match))}",
        f"CATEGORIES:{categories}",
    ]
    if match.time_confirmed:
        start = match.start.astimezone(UTC)
        lines += [
            f"DTSTART:{_utc(start)}",
            f"DTEND:{_utc(start + MATCH_DURATION[match.sport])}",
            "STATUS:CONFIRMED",
        ]
    else:
        day = match.day
        lines += [
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            "STATUS:TENTATIVE",
            "TRANSP:TRANSPARENT",
        ]
    if match.venue:
        lines.append(f"LOCATION:{escape_text(match.venue)}")
    lines.append(f"DESCRIPTION:{escape_text(_description(match))}")
    lines.append("END:VEVENT")
    return lines


_REVISION_FIELDS = {"DTSTAMP", "LAST-MODIFIED", "SEQUENCE"}


def _property(lines: list[str], name: str) -> str | None:
    values = [line.split(":", 1)[1] for line in lines if line.startswith(name + ":")]
    if len(values) > 1:
        raise ValueError(f"Duplicate {name}")
    return values[0] if values else None


def _parse_stamp(value: str) -> datetime:
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", value):
        raise ValueError(f"Invalid UTC timestamp: {value}")
    return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def _event_content(lines: list[str]) -> list[str]:
    # Katlanmış satırlar açılıp karşılaştırılır; yalnızca satır bölünmesi değişince yeni revizyon oluşmaz.
    return sorted(line for line in lines if line.split(":", 1)[0].split(";", 1)[0] not in _REVISION_FIELDS)


def _previous_events(text: str) -> dict[str, list[str]]:
    """Yayındaki dosyanın etkinlikleri (UID -> satırlar); bozuk bir dosya yayını durdurur.

    Genel amaçlı bir iCalendar okuyucusu değildir: yalnızca bu üreticinin yazdığı, tekrarsız etkinlikleri okur.
    """
    lines: list[str] = []
    # Satırı yalnızca CRLF/LF bitirir; str.splitlines() değerin içindeki U+0085/U+2028/U+2029'da da bölerdi.
    raw_lines = text.replace("\r\n", "\n").split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    for line in raw_lines:
        if line.startswith((" ", "\t")):
            if not lines:
                raise ValueError("Orphan folded line")
            lines[-1] += line[1:]
        else:
            lines.append(line)
    if not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR":
        raise ValueError("Invalid previous calendar")
    events: dict[str, list[str]] = {}
    event: list[str] | None = None
    for line in lines[1:-1]:
        if line == "BEGIN:VEVENT" and event is None:
            event = [line]
        elif line == "END:VEVENT" and event is not None:
            event.append(line)
            uid = _property(event, "UID")
            stamp = _property(event, "DTSTAMP")
            modified = _property(event, "LAST-MODIFIED")
            if not uid or uid in events or not stamp or not modified:
                raise ValueError("Missing/duplicate UID or missing DTSTAMP/LAST-MODIFIED")
            _parse_stamp(stamp)
            _parse_stamp(modified)
            sequence = _property(event, "SEQUENCE") or ""
            if not re.fullmatch(r"[0-9]+", sequence) or int(sequence) > 2147483647:
                raise ValueError("Invalid SEQUENCE")
            events[uid] = event
            event = None
        elif line.startswith(("BEGIN:", "END:", "RECURRENCE-ID", "RRULE:", "RDATE:", "EXDATE:")):
            raise ValueError("Unsupported previous calendar structure")
        elif event is not None:
            event.append(line)
    if event is not None:
        raise ValueError("Unclosed previous event")
    return events


def _revision(event: list[str]) -> tuple[int, str]:
    return int(_property(event, "SEQUENCE") or ""), max(_property(event, name) or "" for name in ("DTSTAMP", "LAST-MODIFIED"))


def merged_history(texts: Iterable[str | None]) -> dict[str, list[str]]:
    """Birden çok akışın önceki etkinliklerini birleştirir; aynı UID için en ileri revizyon seçilir.

    Aynı etkinlik hem `-all` hem branş akışında yayınlanır; revizyon (SEQUENCE/DTSTAMP) bir kez,
    hepsinin en yenisi üzerinden hesaplanırsa akışlar birbirinden ayrışmaz ve hiçbirinde geri gitmez.
    """
    merged: dict[str, list[str]] = {}
    for text in texts:
        if text is None:
            continue
        for uid, event in _previous_events(text).items():
            if uid not in merged or _revision(event) > _revision(merged[uid]):
                merged[uid] = event
    return merged


def render_calendar(
    matches: Iterable[Match], name: str, description: str, club: Club, *,
    stamp: datetime, history: dict[str, list[str]] | None = None,
) -> str:
    """`history`: yayındaki etkinlikler (merged_history); değişmeyenler olduğu gibi, revizyonuyla korunur."""
    stamp_text = _utc(stamp)
    old_events = history or {}
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{club.uid_domain}//TR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"NAME:{escape_text(name)}",
        f"X-WR-CALNAME:{escape_text(name)}",
        f"X-WR-CALDESC:{escape_text(description)}",
        f"X-WR-TIMEZONE:{TIMEZONE_ID}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]
    seen: set[str] = set()
    for match in sorted(matches, key=lambda m: m.sort_key):
        uid = f"{match.uid}@{club.uid_domain}"
        if uid in seen:
            raise ValueError(f"Duplicate generated UID: {uid}")
        seen.add(uid)
        candidate = event_lines(match, stamp_text, club)
        old = old_events.get(uid)
        if old is not None and _event_content(old) == _event_content(candidate):
            lines += old
            continue
        sequence, revised = 0, stamp_text
        if old is not None:
            previous_sequence, latest = _revision(old)
            sequence = previous_sequence + 1
            if sequence > 2147483647:
                raise ValueError(f"SEQUENCE overflow: {uid}")
            # Saat geri alınsa ya da aynı saniyede iki revizyon olsa bile zaman damgası geriye gitmez.
            revised = max(revised, _utc(_parse_stamp(latest) + timedelta(seconds=1)))
        candidate[2:3] = [f"DTSTAMP:{revised}", f"LAST-MODIFIED:{revised}", f"SEQUENCE:{sequence}"]
        lines += candidate
    lines.append("END:VCALENDAR")
    return CRLF.join(fold_line(line) for line in lines) + CRLF


def write_if_changed(path: Path, content: str) -> bool:
    """İçerik gerçekten değiştiyse yazar; etkinlik metadata karşılaştırması üreticide yapılır."""
    if path.exists() and path.read_text(encoding="utf-8").splitlines() == content.splitlines():
        return False
    path.write_text(content, encoding="utf-8", newline="")  # newline="" -> CRLF olduğu gibi kalır
    return True
