import unittest
from dataclasses import replace
import tempfile
from pathlib import Path

from data_engineering.pubmed.parser import (
    PubMedMeshHeading,
    parse_efetch_xml,
)
from data_engineering.silver.normalize import NormalizedDate, parse_pubmed_date
from data_engineering.silver.pipeline import (
    RAW_DATA_ROOT,
    SilverRunError,
    _read_topics,
    _validate_output_location,
    topic_link_rows,
)
from data_engineering.silver.quality import evaluate_quality_rules
from data_engineering.silver.sample import select_embedding_sample


ARTICLE_XML = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation>
  <PMID>900</PMID><Article>
    <ArticleTitle>Evidence article</ArticleTitle>
    <Abstract><AbstractText>Evidence text.</AbstractText></Abstract>
    <Journal><JournalIssue><PubDate><Year>2024</Year><Month>Apr</Month>
      <Day>9</Day></PubDate></JournalIssue></Journal>
  </Article>
  <MeshHeadingList><MeshHeading>
    <DescriptorName UI="D000001">Evidence Term</DescriptorName>
  </MeshHeading></MeshHeadingList>
</MedlineCitation></PubmedArticle></PubmedArticleSet>"""


def valid_article():
    return parse_efetch_xml(
        ARTICLE_XML,
        source_run_id="run-test",
        source_batch_id="efetch_000001",
    )[0]


def sample_fixture():
    topics = {
        "100": {"hbb", "brca1"},
        "101": {"hbb"},
        "200": {"tp53", "cftr"},
        "201": {"tp53"},
        "102": {"brca1"},
        "103": {"brca1"},
        "104": {"brca1"},
        "202": {"cftr"},
        "203": {"cftr"},
        "204": {"cftr"},
        "301": {"egfr"},
        "302": {"egfr"},
        "303": {"egfr"},
        "999": {"hbb"},
    }
    return set(topics) - {"999"}, topics


class SilverQualityTests(unittest.TestCase):
    def test_quality_rules_pass_for_complete_article(self):
        article = valid_article()
        normalized_date = parse_pubmed_date(article.publication_dates[0])
        results = evaluate_quality_rules(article, normalized_date, 1)

        self.assertTrue(all(result.passed for result in results))
        self.assertEqual(
            {result.rule_name for result in results},
            {
                "title_present",
                "abstract_status_consistent",
                "abstract_text_eligible",
                "publication_date_parseable",
                "publication_year_in_range",
                "mesh_descriptors_identified",
                "topic_associated",
            },
        )

    def test_each_quality_rule_has_a_failing_fixture(self):
        article = valid_article()
        date = parse_pubmed_date(article.publication_dates[0])
        cases = (
            (
                "title_present",
                replace(article, title=None),
                date,
                1,
            ),
            (
                "abstract_status_consistent",
                replace(article, abstract_text=None),
                date,
                1,
            ),
            (
                "abstract_text_eligible",
                replace(article, abstract_status="empty", abstract_text=None),
                date,
                1,
            ),
            (
                "publication_date_parseable",
                article,
                replace(date, precision="invalid"),
                1,
            ),
            (
                "publication_year_in_range",
                article,
                replace(date, year_in_range=False),
                1,
            ),
            (
                "mesh_descriptors_identified",
                replace(
                    article,
                    mesh_headings=(
                        PubMedMeshHeading(
                            descriptor_ui=None,
                            descriptor_name=None,
                            descriptor_major_topic=None,
                            qualifiers=(),
                        ),
                    ),
                ),
                date,
                1,
            ),
            (
                "topic_associated",
                article,
                date,
                0,
            ),
        )
        for rule_name, case_article, case_date, topic_count in cases:
            with self.subTest(rule=rule_name):
                results = {
                    result.rule_name: result
                    for result in evaluate_quality_rules(
                        case_article,
                        case_date,
                        topic_count,
                    )
                }
                self.assertFalse(results[rule_name].passed)


class SilverSampleTests(unittest.TestCase):
    def test_sample_is_reproducible_complete_and_abstract_eligible(self):
        eligible, topics = sample_fixture()
        first = select_embedding_sample(
            eligible,
            topics,
            seed="seed-a",
            sample_size=10,
        )
        repeated = select_embedding_sample(
            eligible,
            topics,
            seed="seed-a",
            sample_size=10,
        )
        other_seed = select_embedding_sample(
            eligible,
            topics,
            seed="seed-b",
            sample_size=10,
        )

        self.assertEqual(first.pmids, repeated.pmids)
        self.assertEqual(first.checksum, repeated.checksum)
        self.assertNotEqual(first.checksum, other_seed.checksum)
        self.assertEqual(len(first.pmids), 10)
        self.assertEqual(len(set(first.pmids)), 10)
        self.assertTrue(set(first.pmids).issubset(eligible))
        self.assertTrue({"100", "101", "200", "201"}.issubset(first.pmids))
        self.assertEqual(first.stratum_counts, {"brca1": 2, "cftr": 2, "egfr": 2})
        self.assertEqual(set(first.topic_membership_counts), {
            "brca1", "cftr", "egfr", "hbb", "tp53"
        })
        self.assertTrue(all(first.topic_membership_counts.values()))

    def test_sample_rejects_non_equal_remaining_allocation(self):
        eligible, topics = sample_fixture()
        with self.assertRaisesRegex(ValueError, "divide equally"):
            select_embedding_sample(
                eligible,
                topics,
                seed="seed",
                sample_size=9,
            )

    def test_topic_rows_deduplicate_links_and_report_orphans(self):
        mapping = {
            "100": {"hbb", "brca1"},
            "101": {"tp53"},
            "999": {"egfr"},
        }
        links, orphans = topic_link_rows("run", mapping, {"100", "101"})
        self.assertEqual(
            links,
            (
                ("run", "100", "brca1"),
                ("run", "100", "hbb"),
                ("run", "101", "tp53"),
            ),
        )
        self.assertEqual(orphans, (("999", "egfr"),))

    def test_duplicate_topic_map_rows_do_not_multiply_relationships(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "pmid_topics.jsonl"
            path.write_text(
                '{"pmid":"100","topic_keys":["hbb","brca1"]}\n'
                '{"pmid":"100","topic_keys":["hbb"]}\n',
                encoding="utf-8",
            )
            mapping = _read_topics(path)
        links, _ = topic_link_rows("run", mapping, {"100"})
        self.assertEqual(
            links,
            (("run", "100", "brca1"), ("run", "100", "hbb")),
        )

    def test_output_path_cannot_target_bronze_or_raw_data(self):
        run_dir = Path(tempfile.gettempdir()) / "bronze-run-fixture"
        with self.assertRaisesRegex(SilverRunError, "inside the Bronze run"):
            _validate_output_location(run_dir, run_dir / "silver")
        with self.assertRaisesRegex(SilverRunError, "under data/raw/pubmed"):
            _validate_output_location(
                run_dir,
                RAW_DATA_ROOT / "runs" / "fixture",
            )


if __name__ == "__main__":
    unittest.main()
