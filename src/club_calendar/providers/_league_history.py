"""Yayındaki maçlardan lig fikstürünü çıkarır ve yenilenecek haftaları seçer."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta

from ..http import SourceError
from ..models import FOOTBALL, Match
from ..names import fan_name, fold
from ..published import in_season

DEFAULT_LEAGUE_NAME = "Trendyol Süper Lig"
RECENT_DAYS = 7
UPCOMING_DAYS = 21
WEEK_LABEL = re.compile(r"([0-9]+)\. Hafta")


def recent_weeks(history: dict[int, Match], today: date) -> list[int]:
    first = today - timedelta(days=RECENT_DAYS)
    last = today + timedelta(days=UPCOMING_DAYS)
    return sorted(week for week, match in history.items() if first <= match.day <= last)


def by_week(matches: Iterable[Match]) -> dict[int, Match]:
    """Normal sezon maçları, hafta numarasıyla; diğer turlar (ör. play-off) alınmaz."""
    weeks: dict[int, Match] = {}
    for match in matches:
        label = WEEK_LABEL.fullmatch(match.round_label)
        if label is None:
            continue
        if int(label[1]) in weeks:
            raise SourceError(f"Yayındaki takvimde {match.competition} {match.round_label} iki kez var")
        weeks[int(label[1])] = match
    return weeks


def league_history(published: Iterable[Match], today: date) -> dict[int, Match]:
    """Bu sezonun yayındaki Süper Lig maçları, haftaya göre."""
    return by_week(
        match for match in published
        if match.sport == FOOTBALL and match.competition == DEFAULT_LEAGUE_NAME and in_season(match, today)
    )


def _team_key(name: str) -> str:
    # İki fikstür kaynağı arasında bilinen tek yazım farkı.
    name = fold(fan_name(name))
    return {"istanbul basaksehir fk": "istanbul basaksehir"}.get(name, name)


def same_teams(match: Match, home: str, away: str) -> bool:
    return (_team_key(match.home), _team_key(match.away)) == (_team_key(home), _team_key(away))
