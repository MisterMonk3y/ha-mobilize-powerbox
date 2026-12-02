"""Conversion du planning de charge entre heure locale et format cloud Mobilize.

Le cloud stocke le planning sous forme d'une chaîne d'instants ISO-8601 UTC séparés
par des virgules, lus par paires début/fin :
"2026-12-02T00:04:00.000Z,2026-12-02T06:04:00.000Z,...". Seule l'heure UTC compte :
le planning se répète chaque jour et ni l'appli ni le cloud ne le recalent au
changement d'heure. On convertit donc les plages locales avec le décalage du jour.

Module pur (sans Home Assistant) pour être testable et réutilisable par le script
de preuve de concept.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "Europe/Paris"
MINUTES_PER_DAY = 24 * 60
_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::00)?$")
_ISO_FORMAT = "%Y-%m-%dT%H:%M:%S.000Z"


class ScheduleError(ValueError):
    """Plage horaire mal formée ou qui en chevauche une autre."""


@dataclass(frozen=True)
class Slot:
    """Plage horaire locale, en minutes depuis minuit. end < start : passe minuit."""

    start: int
    end: int

    @property
    def start_hhmm(self) -> str:
        return _format_minutes(self.start)

    @property
    def end_hhmm(self) -> str:
        return _format_minutes(self.end)

    def as_dict(self) -> dict[str, str]:
        return {"start": self.start_hhmm, "end": self.end_hhmm}

    def _segments(self) -> list[tuple[int, int]]:
        """Intervalles [début, fin) dans la journée, coupés à minuit."""
        if self.end > self.start:
            return [(self.start, self.end)]
        return [(self.start, MINUTES_PER_DAY), (0, self.end)]


def _format_minutes(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def parse_hhmm(value: object) -> int:
    """Convertit "HH:MM" (ou "HH:MM:00") en minutes depuis minuit."""
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    match = _HHMM_RE.match(str(value).strip())
    if not match:
        raise ScheduleError(f"Heure invalide : {value!r} (format attendu HH:MM)")
    return int(match.group(1)) * 60 + int(match.group(2))


def validate_slots(slots: object) -> list[Slot]:
    """Valide une liste de plages {"start", "end"} et la trie par heure de début."""
    if not isinstance(slots, (list, tuple)) or not slots:
        raise ScheduleError("Il faut au moins une plage horaire")

    parsed: list[Slot] = []
    for index, raw in enumerate(slots, start=1):
        if not isinstance(raw, dict) or "start" not in raw or "end" not in raw:
            raise ScheduleError(f"Plage {index} : il faut les clés 'start' et 'end'")
        slot = Slot(parse_hhmm(raw["start"]), parse_hhmm(raw["end"]))
        if slot.start == slot.end:
            raise ScheduleError(
                f"Plage {index} ({slot.start_hhmm}-{slot.end_hhmm}) : durée nulle"
            )
        parsed.append(slot)

    parsed.sort(key=lambda s: s.start)
    for i, first in enumerate(parsed):
        for second in parsed[i + 1 :]:
            for a_start, a_end in first._segments():
                for b_start, b_end in second._segments():
                    if a_start < b_end and b_start < a_end:
                        raise ScheduleError(
                            f"Les plages {first.start_hhmm}-{first.end_hhmm} et "
                            f"{second.start_hhmm}-{second.end_hhmm} se chevauchent"
                        )
    return parsed


def _to_utc(day: date, minutes: int, tz: ZoneInfo) -> datetime:
    local = datetime.combine(day, time(minutes // 60, minutes % 60), tzinfo=tz)
    return local.astimezone(timezone.utc)


def slots_to_cloud_dates(
    slots: list[Slot], day: date, tz: ZoneInfo | str = DEFAULT_TIMEZONE
) -> str:
    """Construit la chaîne `dates` du cloud pour les plages locales du jour `day`.

    Chaque instant est converti avec le décalage UTC en vigueur à cet instant :
    01:34 à Paris en été devient 23:34Z la veille.
    """
    if isinstance(tz, str):
        tz = ZoneInfo(tz)
    instants: list[str] = []
    for slot in slots:
        start = _to_utc(day, slot.start, tz)
        end_day = day if slot.end > slot.start else day + timedelta(days=1)
        end = _to_utc(end_day, slot.end, tz)
        instants.append(start.strftime(_ISO_FORMAT))
        instants.append(end.strftime(_ISO_FORMAT))
    return ",".join(instants)


def parse_cloud_dates(dates: str | None) -> list[tuple[datetime, datetime]]:
    """Lit la chaîne `dates` du cloud en paires (début, fin) UTC."""
    if not dates or not str(dates).strip():
        return []
    parts = [part.strip() for part in str(dates).split(",") if part.strip()]
    if len(parts) % 2:
        raise ScheduleError(f"Nombre d'instants impair dans le planning cloud ({len(parts)})")
    instants = []
    for part in parts:
        try:
            parsed = datetime.fromisoformat(part.replace("Z", "+00:00"))
        except ValueError as err:
            raise ScheduleError(f"Instant invalide dans le planning cloud : {part!r}") from err
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        instants.append(parsed.astimezone(timezone.utc))
    return list(zip(instants[0::2], instants[1::2]))


def cloud_dates_key(dates: str | None) -> tuple[tuple[str, str], ...]:
    """Clé de comparaison : plages en HH:MM UTC, triées, sans les dates.

    Le cloud ne se sert de la date que pour porter l'heure ; deux chaînes écrites
    à des jours différents mais aux mêmes heures UTC décrivent le même planning.
    """
    return tuple(
        sorted(
            (start.strftime("%H:%M"), end.strftime("%H:%M"))
            for start, end in parse_cloud_dates(dates)
        )
    )


def cloud_dates_to_local(
    dates: str | None, day: date, tz: ZoneInfo | str = DEFAULT_TIMEZONE
) -> list[dict[str, str]]:
    """Plages du cloud exprimées en heure locale, avec le décalage du jour `day`.

    C'est ce que la borne applique ce jour-là : les heures UTC stockées, vues
    depuis l'heure locale du moment.
    """
    if isinstance(tz, str):
        tz = ZoneInfo(tz)
    result = []
    for start_hm, end_hm in cloud_dates_key(dates):
        local = []
        for hm in (start_hm, end_hm):
            hour, minute = (int(x) for x in hm.split(":"))
            utc = datetime.combine(day, time(hour, minute), tzinfo=timezone.utc)
            local.append(utc.astimezone(tz).strftime("%H:%M"))
        result.append({"start": local[0], "end": local[1]})
    result.sort(key=lambda s: s["start"])
    return result


def utc_slots(dates: str | None) -> list[dict[str, str]]:
    """Plages du cloud en HH:MM UTC, pour l'affichage."""
    return [{"start": start, "end": end} for start, end in cloud_dates_key(dates)]
