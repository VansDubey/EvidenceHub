from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from urllib.parse import unquote

from data_engineering.pubmed.parser import PubMedDate


DatePrecision = Literal["day", "month", "year", "range", "season", "invalid", "missing"]

_MONTHS = {
    name.casefold(): month
    for month, names in enumerate(
        (
            (),
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=0,
    )
    for name in names
}
_SEASONS = {"spring", "summer", "autumn", "fall", "winter"}


@dataclass(frozen=True)
class NormalizedDate:
    date_source: str
    raw_text: str | None
    raw_year: str | None
    raw_month: str | None
    raw_day: str | None
    raw_season: str | None
    raw_medline_date: str | None
    year: int | None
    month: int | None
    day: int | None
    precision: DatePrecision
    publication_date: str | None
    year_in_range: bool | None


def normalize_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = unicodedata.normalize("NFC", value)
    return " ".join(normalized.split())


def normalize_doi(value: str | None) -> str | None:
    normalized = normalize_text(value)
    if not normalized:
        return None
    doi = unquote(normalized).strip()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
    ):
        if doi.casefold().startswith(prefix):
            doi = doi[len(prefix):]
            break
    doi = re.sub(r"^doi\s*:\s*", "", doi, flags=re.IGNORECASE).strip()
    doi = doi.rstrip(".,;")
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi, flags=re.IGNORECASE):
        return None
    return doi.casefold()


def _raw_date_text(pubmed_date: PubMedDate) -> str | None:
    if pubmed_date.medline_date:
        return pubmed_date.medline_date
    components = (
        pubmed_date.year,
        pubmed_date.month,
        pubmed_date.day,
        pubmed_date.season,
    )
    text = " ".join(component for component in components if component)
    return text or None


def _month_number(value: str | None) -> int | None:
    if value is None:
        return None
    token = value.strip().casefold()
    if token.isdigit():
        number = int(token)
        return number if 1 <= number <= 12 else None
    return _MONTHS.get(token)


def _date_result(
    pubmed_date: PubMedDate | None,
    *,
    year: int | None,
    month: int | None,
    day: int | None,
    precision: DatePrecision,
    current_year: int,
) -> NormalizedDate:
    if pubmed_date is None:
        return NormalizedDate(
            date_source="missing",
            raw_text=None,
            raw_year=None,
            raw_month=None,
            raw_day=None,
            raw_season=None,
            raw_medline_date=None,
            year=None,
            month=None,
            day=None,
            precision="missing",
            publication_date=None,
            year_in_range=None,
        )

    publication_date = None
    if precision == "day" and year is not None and month is not None and day is not None:
        publication_date = date(year, month, day).isoformat()
    return NormalizedDate(
        date_source=pubmed_date.source,
        raw_text=_raw_date_text(pubmed_date),
        raw_year=pubmed_date.year,
        raw_month=pubmed_date.month,
        raw_day=pubmed_date.day,
        raw_season=pubmed_date.season,
        raw_medline_date=pubmed_date.medline_date,
        year=year,
        month=month,
        day=day,
        precision=precision,
        publication_date=publication_date,
        year_in_range=(
            None if year is None else 1950 <= year <= current_year
        ),
    )


def parse_pubmed_date(
    pubmed_date: PubMedDate | None,
    *,
    current_year: int | None = None,
) -> NormalizedDate:
    """Normalize one PubMed date without filling in unknown date components."""
    year_limit = current_year if current_year is not None else datetime.now().year
    if pubmed_date is None:
        return _date_result(
            None,
            year=None,
            month=None,
            day=None,
            precision="missing",
            current_year=year_limit,
        )

    raw_year = (pubmed_date.year or "").strip()
    raw_month = (pubmed_date.month or "").strip()
    raw_day = (pubmed_date.day or "").strip()
    raw_season = (pubmed_date.season or "").strip()
    medline_date = (pubmed_date.medline_date or "").strip()

    if medline_date and not any((raw_year, raw_month, raw_day, raw_season)):
        if re.search(r"\b\d{4}\s*[-–/]\s*\d{2,4}\b", medline_date):
            return _date_result(
                pubmed_date, year=None, month=None, day=None,
                precision="range", current_year=year_limit,
            )
        if re.search(r"\b\d{4}\s+[A-Za-z]+\s*[-–/]\s*[A-Za-z]+\b", medline_date):
            return _date_result(
                pubmed_date, year=None, month=None, day=None,
                precision="range", current_year=year_limit,
            )
        medline_match = re.fullmatch(
            r"\s*(\d{4})(?:\s+([A-Za-z]+|\d{1,2}))?(?:\s+(\d{1,2}))?\s*",
            medline_date,
        )
        if medline_match:
            raw_year = medline_match.group(1)
            raw_month = medline_match.group(2) or ""
            raw_day = medline_match.group(3) or ""
        else:
            return _date_result(
                pubmed_date, year=None, month=None, day=None,
                precision="invalid", current_year=year_limit,
            )

    if not any((raw_year, raw_month, raw_day, raw_season)):
        return _date_result(
            pubmed_date, year=None, month=None, day=None,
            precision="missing", current_year=year_limit,
        )
    if re.fullmatch(r"\d{4}\s*[-–/]\s*\d{2,4}", raw_year):
        return _date_result(
            pubmed_date, year=None, month=None, day=None,
            precision="range", current_year=year_limit,
        )
    if raw_year and not re.fullmatch(r"\d{4}", raw_year):
        return _date_result(
            pubmed_date, year=None, month=None, day=None,
            precision="invalid", current_year=year_limit,
        )

    year = int(raw_year) if raw_year else None
    if raw_season:
        if raw_season.casefold() not in _SEASONS or raw_month or raw_day:
            return _date_result(
                pubmed_date, year=year, month=None, day=None,
                precision="invalid", current_year=year_limit,
            )
        return _date_result(
            pubmed_date, year=year, month=None, day=None,
            precision="season", current_year=year_limit,
        )

    month = _month_number(raw_month) if raw_month else None
    if raw_month and month is None:
        return _date_result(
            pubmed_date, year=year, month=None, day=None,
            precision="invalid", current_year=year_limit,
        )
    if raw_day and not raw_day.isdigit():
        return _date_result(
            pubmed_date, year=year, month=month, day=None,
            precision="invalid", current_year=year_limit,
        )
    day = int(raw_day) if raw_day else None
    if (month is not None or day is not None) and year is None:
        return _date_result(
            pubmed_date, year=None, month=month, day=day,
            precision="invalid", current_year=year_limit,
        )
    if day is not None and month is None:
        return _date_result(
            pubmed_date, year=year, month=None, day=day,
            precision="invalid", current_year=year_limit,
        )
    if year is None:
        precision: DatePrecision = "missing"
    elif month is None:
        precision = "year"
    elif day is None:
        precision = "month"
    else:
        try:
            date(year, month, day)
        except ValueError:
            return _date_result(
                pubmed_date, year=year, month=month, day=day,
                precision="invalid", current_year=year_limit,
            )
        precision = "day"
    return _date_result(
        pubmed_date,
        year=year,
        month=month,
        day=day,
        precision=precision,
        current_year=year_limit,
    )


def choose_primary_date(dates: tuple[PubMedDate, ...]) -> NormalizedDate:
    parsed = tuple(parse_pubmed_date(item) for item in dates)
    for candidate in parsed:
        if candidate.precision == "day":
            return candidate
    for candidate in parsed:
        if candidate.precision not in {"missing", "invalid"}:
            return candidate
    if parsed:
        return parsed[0]
    return parse_pubmed_date(None)
