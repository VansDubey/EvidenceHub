import unittest

from data_engineering.pubmed.parser import PubMedDate
from data_engineering.silver.normalize import (
    choose_primary_date,
    normalize_doi,
    normalize_text,
    parse_pubmed_date,
)


def pubmed_date(
    year=None,
    month=None,
    day=None,
    season=None,
    medline_date=None,
    source="journal_pub_date",
):
    return PubMedDate(
        source=source,
        year=year,
        month=month,
        day=day,
        season=season,
        medline_date=medline_date,
    )


class PubMedNormalizationTests(unittest.TestCase):
    def test_normalizes_unicode_to_nfc_and_collapses_whitespace(self):
        self.assertEqual(normalize_text(" e\u0301 \n  evidence\t"), "é evidence")
        self.assertIsNone(normalize_text(None))
        self.assertEqual(normalize_text(" \n\t "), "")

    def test_normalizes_supported_doi_variants_and_rejects_invalid_values(self):
        variants = (
            "10.1000/ABC.1",
            "doi:10.1000/ABC.1",
            "https://doi.org/10.1000/ABC.1",
            "http://dx.doi.org/10.1000/ABC.1",
        )
        self.assertEqual(
            {normalize_doi(value) for value in variants},
            {"10.1000/abc.1"},
        )
        self.assertIsNone(normalize_doi(None))
        self.assertIsNone(normalize_doi("not a DOI"))

    def test_parses_day_month_year_range_season_invalid_and_missing_dates(self):
        cases = (
            (pubmed_date("2024", "Apr", "9"), "day", "2024-04-09"),
            (pubmed_date("2024", "4"), "month", None),
            (pubmed_date("2024"), "year", None),
            (pubmed_date(medline_date="1998-99"), "range", None),
            (pubmed_date("2024", season="Winter"), "season", None),
            (pubmed_date("2024", "Smarch"), "invalid", None),
            (pubmed_date(), "missing", None),
        )
        for value, precision, publication_date in cases:
            with self.subTest(value=value):
                result = parse_pubmed_date(value, current_year=2025)
                self.assertEqual(result.precision, precision)
                self.assertEqual(result.publication_date, publication_date)

    def test_keeps_raw_date_source_and_does_not_invent_date_components(self):
        year_only = pubmed_date("2024", source="article_date")
        result = parse_pubmed_date(year_only, current_year=2025)
        self.assertEqual(result.date_source, "article_date")
        self.assertEqual(result.raw_year, "2024")
        self.assertEqual(result.raw_text, "2024")
        self.assertIsNone(result.month)
        self.assertIsNone(result.day)

        month_only = parse_pubmed_date(
            pubmed_date("2024", "May"),
            current_year=2025,
        )
        self.assertEqual(month_only.precision, "month")
        self.assertEqual(month_only.month, 5)
        self.assertIsNone(month_only.day)
        self.assertIsNone(month_only.publication_date)

    def test_out_of_range_year_is_flagged_and_not_corrected(self):
        result = parse_pubmed_date(pubmed_date("1949"), current_year=2025)
        self.assertEqual(result.year, 1949)
        self.assertFalse(result.year_in_range)
        self.assertEqual(result.precision, "year")
        self.assertIsNone(result.publication_date)

    def test_primary_date_prefers_day_precision_without_discarding_raw_candidates(self):
        month = pubmed_date("2024", "Apr", source="journal_pub_date")
        day = pubmed_date("2024", "4", "9", source="article_date")
        selected = choose_primary_date((month, day))
        self.assertEqual(selected.date_source, "article_date")
        self.assertEqual(selected.publication_date, "2024-04-09")


if __name__ == "__main__":
    unittest.main()
