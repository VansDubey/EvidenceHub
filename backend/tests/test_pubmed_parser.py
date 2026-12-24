import hashlib
import tempfile
import unittest
from pathlib import Path

from data_engineering.pubmed.parser import (
    PubMedParseError,
    parse_efetch_xml,
    parse_efetch_xml_with_issues,
)


class PubMedParserTests(unittest.TestCase):
    def parse(self, xml):
        return parse_efetch_xml(
            xml,
            source_run_id="run-1",
            source_batch_id="efetch_000001",
        )

    def test_extracts_article_metadata_nested_text_and_lineage(self):
        xml = b"""<PubmedArticleSet>
          <PubmedArticle>
            <MedlineCitation>
              <PMID Version="1">101</PMID>
              <Article>
                <Journal>
                  <Title>Journal <i>of</i> Evidence</Title>
                  <JournalIssue><PubDate><Year>2024</Year><Month>Apr</Month></PubDate></JournalIssue>
                </Journal>
                <ArticleTitle>BRCA <i>repair</i> evidence</ArticleTitle>
                <ELocationID EIdType="doi">10.1000/fallback</ELocationID>
                <Abstract>
                  <AbstractText Label="BACKGROUND" NlmCategory="BACKGROUND">DNA <i>repair</i>.</AbstractText>
                  <AbstractText Label="RESULTS" NlmCategory="RESULTS">Evidence was found.</AbstractText>
                </Abstract>
                <AuthorList>
                  <Author><LastName>Dubey</LastName><ForeName>Vanshika</ForeName><Initials>V</Initials>
                    <Identifier Source="ORCID">0000-0001-2345-6789</Identifier></Author>
                  <Author><CollectiveName>Evidence Consortium</CollectiveName></Author>
                </AuthorList>
                <PublicationTypeList>
                  <PublicationType UI="D016428" MajorTopicYN="Y">Journal Article</PublicationType>
                </PublicationTypeList>
                <ArticleDate DateType="Electronic"><Year>2023</Year><Month>12</Month><Day>31</Day></ArticleDate>
              </Article>
              <MeshHeadingList>
                <MeshHeading>
                  <DescriptorName UI="D001943" MajorTopicYN="Y">Breast Neoplasms</DescriptorName>
                  <QualifierName UI="Q000235" MajorTopicYN="N">genetics</QualifierName>
                </MeshHeading>
              </MeshHeadingList>
            </MedlineCitation>
            <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1000/primary</ArticleId></ArticleIdList></PubmedData>
          </PubmedArticle>
        </PubmedArticleSet>"""

        (article,) = self.parse(xml)

        self.assertEqual(article.pmid, "101")
        self.assertEqual(article.title, "BRCA repair evidence")
        self.assertEqual(article.journal_title, "Journal of Evidence")
        self.assertEqual(article.doi, "10.1000/primary")
        self.assertEqual(article.abstract_status, "present")
        self.assertEqual(article.abstract_text, "DNA repair. Evidence was found.")
        self.assertEqual(
            [section.label for section in article.abstract_sections],
            ["BACKGROUND", "RESULTS"],
        )
        self.assertEqual(article.publication_dates[0].source, "journal_pub_date")
        self.assertEqual(article.publication_dates[0].year, "2024")
        self.assertEqual(article.publication_dates[1].source, "article_date")
        self.assertEqual(article.authors[0].fore_name, "Vanshika")
        self.assertEqual(
            article.authors[0].identifiers[0].identifier,
            "0000-0001-2345-6789",
        )
        self.assertEqual(article.authors[1].collective_name, "Evidence Consortium")
        self.assertEqual(article.mesh_headings[0].descriptor_ui, "D001943")
        self.assertEqual(
            article.mesh_headings[0].qualifiers[0].name,
            "genetics",
        )
        self.assertEqual(article.publication_types[0].name, "Journal Article")
        self.assertEqual(article.source_run_id, "run-1")
        self.assertEqual(article.source_batch_id, "efetch_000001")

    def test_distinguishes_missing_and_empty_abstracts_and_keeps_multiple_records(self):
        xml = b"""<PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>201</PMID><Article>
            <ArticleTitle>Has no abstract element</ArticleTitle>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>202</PMID><Article>
            <Abstract><AbstractText>  </AbstractText></Abstract>
          </Article></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""

        first, second = self.parse(xml)

        self.assertEqual(first.abstract_status, "missing")
        self.assertIsNone(first.abstract_text)
        self.assertEqual(second.abstract_status, "empty")
        self.assertEqual(second.abstract_text, "  ")

    def test_parses_book_articles_and_uses_book_title_when_chapter_title_is_absent(self):
        xml = b"""<PubmedArticleSet>
          <PubmedBookArticle><BookDocument>
            <PMID>301</PMID>
            <Book><BookTitle>Clinical Evidence</BookTitle><PubDate><Year>2018</Year></PubDate></Book>
            <AuthorList><Author><LastName>Author</LastName><ForeName>First</ForeName></Author></AuthorList>
            <PublicationTypeList><PublicationType UI="D016428">Book</PublicationType></PublicationTypeList>
          </BookDocument></PubmedBookArticle>
          <PubmedArticle><MedlineCitation><PMID>302</PMID><Article>
            <ArticleTitle>Following article</ArticleTitle>
          </Article></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""

        book, article = self.parse(xml)

        self.assertEqual((book.pmid, article.pmid), ("301", "302"))
        self.assertEqual(book.title, "Clinical Evidence")
        self.assertEqual(book.book_title, "Clinical Evidence")
        self.assertIsNone(book.journal_title)
        self.assertEqual(book.publication_dates[0].source, "book_pub_date")
        self.assertEqual(book.publication_dates[0].year, "2018")
        self.assertEqual(book.authors[0].last_name, "Author")
        self.assertEqual(book.publication_types[0].name, "Book")

    def test_rejects_malformed_xml_wrong_root_missing_pmid_and_duplicate_pmids(self):
        invalid_xml = (
            b"<PubmedArticleSet>",
            b"<UnexpectedRoot />",
            b"<PubmedArticleSet><PubmedArticle /></PubmedArticleSet>",
            b"""<PubmedArticleSet>
              <PubmedArticle><MedlineCitation><PMID>401</PMID></MedlineCitation></PubmedArticle>
              <PubmedArticle><MedlineCitation><PMID>401</PMID></MedlineCitation></PubmedArticle>
            </PubmedArticleSet>""",
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            fixture_path = Path(temporary_directory) / "source.xml"
            for xml in invalid_xml:
                with self.subTest(xml=xml):
                    fixture_path.write_bytes(xml)
                    before = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
                    with self.assertRaises(PubMedParseError):
                        self.parse(fixture_path.read_bytes())
                    after = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
                    self.assertEqual(after, before)

    def test_tolerant_parser_keeps_good_records_and_first_duplicate(self):
        xml = b"""<PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>501</PMID><Article>
            <ArticleTitle>First record</ArticleTitle>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><ArticleTitle>Missing PMID</ArticleTitle>
          </MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>501</PMID><Article>
            <ArticleTitle>Duplicate record</ArticleTitle>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>502</PMID><Article>
            <ArticleTitle>Good record after failures</ArticleTitle>
          </Article></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""
        with tempfile.TemporaryDirectory() as temporary_directory:
            fixture_path = Path(temporary_directory) / "source.xml"
            fixture_path.write_bytes(xml)
            before = hashlib.sha256(fixture_path.read_bytes()).hexdigest()

            result = parse_efetch_xml_with_issues(
                fixture_path.read_bytes(),
                source_run_id="run-1",
                source_batch_id="efetch_000001",
            )

            after = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
        self.assertEqual([record.pmid for record in result.records], ["501", "502"])
        self.assertEqual(
            [issue.code for issue in result.issues],
            ["invalid_article_record", "duplicate_pmid"],
        )
        self.assertEqual(result.issues[0].record_index, 2)
        self.assertEqual(after, before)

    def test_requires_source_lineage(self):
        with self.assertRaisesRegex(ValueError, "source_run_id"):
            parse_efetch_xml(
                b"<PubmedArticleSet />",
                source_run_id=" ",
                source_batch_id="efetch_000001",
            )
        with self.assertRaisesRegex(ValueError, "source_batch_id"):
            parse_efetch_xml(
                b"<PubmedArticleSet />",
                source_run_id="run-1",
                source_batch_id="",
            )


if __name__ == "__main__":
    unittest.main()
