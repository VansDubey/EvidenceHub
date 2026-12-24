from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from xml.etree import ElementTree


AbstractStatus = Literal["present", "empty", "missing"]
PublicationDateStatus = Literal["present", "missing"]


class XMLInspectionError(ValueError):
    """Raised when an EFetch response is not a valid PubMed XML document."""


@dataclass(frozen=True)
class PubMedRecordInspection:
    pmid: str
    abstract_status: AbstractStatus
    publication_date_status: PublicationDateStatus


@dataclass(frozen=True)
class EFetchInspection:
    records: tuple[PubMedRecordInspection, ...]

    @property
    def record_count(self) -> int:
        return len(self.records)

    @property
    def records_with_abstracts(self) -> int:
        return sum(record.abstract_status == "present" for record in self.records)

    @property
    def records_without_abstracts(self) -> int:
        return self.record_count - self.records_with_abstracts

    @property
    def records_with_empty_abstracts(self) -> int:
        return sum(record.abstract_status == "empty" for record in self.records)

    @property
    def records_without_publication_dates(self) -> int:
        return sum(
            record.publication_date_status == "missing" for record in self.records
        )


def inspect_efetch_xml(raw_xml: bytes | str) -> EFetchInspection:
    """Validate PubMed XML and summarize each returned record's PMID and abstract."""
    try:
        root = ElementTree.fromstring(raw_xml)
    except ElementTree.ParseError as error:
        raise XMLInspectionError("EFetch response is not well-formed XML.") from error

    if root.tag != "PubmedArticleSet":
        raise XMLInspectionError(
            "EFetch XML root must be PubmedArticleSet."
        )

    article_elements = root.findall(".//PubmedArticle")
    book_elements = root.findall(".//PubmedBookArticle")
    records = []

    for article in (*article_elements, *book_elements):
        pmid_element = article.find(".//PMID")
        pmid = pmid_element.text.strip() if pmid_element is not None and pmid_element.text else ""
        if not pmid:
            raise XMLInspectionError(
                "An EFetch article record is missing its PMID."
            )

        abstract_element = article.find(".//Abstract")
        if abstract_element is None:
            abstract_status: AbstractStatus = "missing"
        else:
            abstract_text = "".join(
                text
                for element in abstract_element.findall(".//AbstractText")
                for text in element.itertext()
            ).strip()
            abstract_status = "present" if abstract_text else "empty"

        publication_date_elements = (
            *article.findall(".//PubDate"),
            *article.findall(".//ArticleDate"),
        )
        publication_date_present = any(
            any(text.strip() for text in element.itertext())
            for element in publication_date_elements
        )
        records.append(
            PubMedRecordInspection(
                pmid=pmid,
                abstract_status=abstract_status,
                publication_date_status=(
                    "present" if publication_date_present else "missing"
                ),
            )
        )

    return EFetchInspection(records=tuple(records))
