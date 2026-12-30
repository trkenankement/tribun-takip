"""Elle eklenen maçlar (ek-maclar.json): resmî olarak duyurulan ama okunan kaynaklarda listelenmeyen kupa maçları."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, time
from pathlib import Path

from .club import Club, canonical_team_name
from .models import BASKETBALL, FOOTBALL, Match, kickoff_or_day
from .names import fan_name, fold
from .published import in_season

SOURCE = "extra"
FILENAME = "ek-maclar.json"
_SPORTS = {"futbol": FOOTBALL, "basketbol": BASKETBALL}
_REQUIRED = ("kimlik", "spor", "kupa", "tarih", "ev_sahibi", "deplasman")
_OPTIONAL = ("tur", "saat", "yer", "sonuc", "baglanti")
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_LINK = re.compile(r"https://[^\s\"<>]+")
SAME_MATCH_DAYS = 3  # kaynak aynı maçı sonradan birkaç gün farkla listeleyebilir


def _match(item: object) -> Match:
    if not isinstance(item, dict):
        raise ValueError("her maç { } içinde yazılmalı")
    if unknown := item.keys() - {*_REQUIRED, *_OPTIONAL}:
        raise ValueError(f"bilinmeyen alan: {', '.join(sorted(unknown))}")
    values = {name: item.get(name, "") for name in (*_REQUIRED, *_OPTIONAL)}
    if wrong := [name for name, value in values.items() if not isinstance(value, str) or "\n" in value]:
        raise ValueError(f"tek satırlık metin olmalı: {', '.join(wrong)}")
    values = {name: value.strip() for name, value in values.items()}
    if missing := [name for name in _REQUIRED if not values[name]]:
        raise ValueError(f"eksik alan: {', '.join(missing)}")
    if not _ID.fullmatch(values["kimlik"]):
        raise ValueError("kimlik küçük ASCII harf, rakam ve tireden oluşmalı")
    if values["spor"] not in _SPORTS:
        raise ValueError("spor 'futbol' ya da 'basketbol' olmalı")
    if "Kupa" not in values["kupa"]:
        raise ValueError("yalnızca kupa maçları eklenebilir (adında 'Kupa' geçmeli)")
    if values["sonuc"] and not re.fullmatch(r"\d+-\d+(?: \(pen\. \d+-\d+\))?", values["sonuc"]):
        raise ValueError("sonuc '2-1' ya da '1-1 (pen. 4-2)' biçiminde olmalı")
    if values["baglanti"] and not _LINK.fullmatch(values["baglanti"]):
        raise ValueError("baglanti https:// ile başlamalı")
    clock = time.fromisoformat(values["saat"]) if values["saat"] else None
    return Match(
        source=SOURCE,
        source_id=values["kimlik"],
        sport=_SPORTS[values["spor"]],
        competition=values["kupa"],
        round_label=values["tur"],
        start=kickoff_or_day(date.fromisoformat(values["tarih"]), clock and clock.hour, clock and clock.minute),
        home=values["ev_sahibi"],
        away=values["deplasman"],
        venue=values["yer"],
        result=values["sonuc"],
        info_url=values["baglanti"],
    )


def load(path: Path) -> list[Match]:
    """Dosyadaki maçlar; hatalı bir kayıt, hangi maç olduğunu söyleyen bir ValueError verir."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path.name} okunamadı: {exc}") from exc
    if not isinstance(items, list):
        raise ValueError(f"{path.name}: maçlar [ ] içinde bir liste olmalı")
    matches: list[Match] = []
    for number, item in enumerate(items, 1):
        try:
            match = _match(item)
            if any(match.source_id == other.source_id for other in matches):
                raise ValueError(f"kimlik iki kez kullanılmış: {match.source_id}")
        except ValueError as exc:
            raise ValueError(f"{path.name}, {number}. maç: {exc}") from exc
        matches.append(match)
    return matches


def for_club(extras: Iterable[Match], club: Club, today: date) -> list[Match]:
    return [m for m in extras if in_season(m, today) and (club.matches(m.home) or club.matches(m.away))]


def _teams(match: Match) -> frozenset[str]:
    return frozenset(fold(canonical_team_name(n) or fan_name(n, match.sport)) for n in (match.home, match.away))


def _same(extra: Match, match: Match) -> bool:
    return (
        extra.sport == match.sport and "Kupa" in match.competition and _teams(extra) == _teams(match)
        and abs((extra.day - match.day).days) <= SAME_MATCH_DAYS
    )


def adopt(matches: Iterable[Match], extras: Sequence[Match]) -> list[Match]:
    """Kaynak, elle eklenmiş bir maçı sonradan listelerse maç iki kez görünmez: aynı etkinlik kaynağın saati ve
    sonucuyla güncellenir, kaynağın vermediği bilgiler dosyadan tamamlanır."""
    result = []
    for match in matches:
        extra = next((e for e in extras if _same(e, match)), None)
        if extra is not None:
            match = replace(
                match,
                calendar_uid=extra.uid,
                start=match.start if match.time_confirmed or match.day != extra.day else extra.start,
                competition=extra.competition,
                round_label=extra.round_label or match.round_label,
                venue=extra.venue or match.venue,
                result=match.result or extra.result,
            )
        result.append(match)
    return result
