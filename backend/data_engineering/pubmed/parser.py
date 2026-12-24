from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from xml.etree import ElementTree

from .xml_inspection import AbstractStatus


PublicationDateSource = Literal[
    "journal_pub_date",
    "article_date",
    "book_pub_date",
]


class PubMedParseError(ValueError):
    """Raised when a PubMed XML document cannot produce valid article records."""


@dataclass(frozen=True)
class PubMedRecordParseIssue:
    record_index: int
    code: str
    message: str


@dataclass(frozen=True)
class PubMedBatchParseResult:
    records: tuple[PubMedArticleRecord, ...]
    issues: tuple[PubMedRecordParseIssue, ...]


@dataclass(frozen=True)
class PubMedAbstractSection:
    label: str | None
    category: str | None
    text: str


@dataclass(frozen=True)
class PubMedAuthorIdentifier:
    source: str | None
    identifier: str | None


@dataclass(frozen=True)
class PubMedAuthor:
    last_name: str | None
    fore_name: str | None
    initials: str | None
    suffix: str | None
    collective_name: str | None
    identifiers: tuple[PubMedAuthorIdentifier, ...]


@dataclass(frozen=True)
class PubMedDate:
    source: PublicationDateSource
    year: str | None
    month: str | None
    day: str | None
    season: str | None
    medline_date: str | None


@dataclass(frozen=True)
class PubMedMeshQualifier:
    ui: str | None
    name: str | None
    major_topic: str | None


@dataclass(frozen=True)
class PubMedMeshHeading:
    descriptor_ui: str | None
    descriptor_name: str | None
    descriptor_major_topic: str | None
    qualifiers: tuple[PubMedMeshQualifier, ...]


@dataclass(frozen=True)
class PubMedPublicationType:
    ui: str | None
    name: str | None
    major_topic: str | None


@dataclass(frozen=True)
class PubMedArticleRecord:
    pmid: str
    title: str | None
    abstract_text: str | None
    abstract_status: AbstractStatus
    abstract_sections: tuple[PubMedAbstractSection, ...]
    journal_title: str | None
    book_title: str | None
    doi: str | None
    publication_dates: tuple[PubMedDate, ...]
    authors: tuple[PubMedAuthor, ...]
    mesh_headings: tuple[PubMedMeshHeading, ...]
    publication_types: tuple[PubMedPublicationType, ...]
    source_run_id: str
    source_batch_id: str


def _text(element: ElementTree.Element | None) -> str | None:
    if element is None:
        return None
    return "".join(element.itertext())


def _date(
    element: ElementTree.Element,
    source: PublicationDateSource,
) -> PubMedDate:
    return PubMedDate(
        source=source,
        year=_text(element.find("./Year")),
        month=_text(element.find("./Month")),
        day=_text(element.find("./Day")),
        season=_text(element.find("./Season")),
        medline_date=_text(element.find("./MedlineDate")),
    )


def _publication_dates(
    record: ElementTree.Element,
    article: ElementTree.Element | None,
    book: ElementTree.Element | None,
    *,
    is_book: bool,
) -> tuple[PubMedDate, ...]:
    dates: list[PubMedDate] = []
    if is_book:
        book_pub_date = book.find("./PubDate") if book is not None else None
        if book_pub_date is None:
            book_document = record.find("./BookDocument")
            book_pub_date = (
                book_document.find("./PubDate")
                if book_document is not None
                else None
            )
        if book_pub_date is not None:
            dates.append(_date(book_pub_date, "book_pub_date"))
        return tuple(dates)

    if article is None:
        return ()

    journal_pub_date = article.find("./Journal/JournalIssue/PubDate")
    if journal_pub_date is not None:
        dates.append(_date(journal_pub_date, "journal_pub_date"))
    dates.extend(
        _date(article_date, "article_date")
        for article_date in article.findall("./ArticleDate")
    )
    return tuple(dates)


def _abstract(
    content: ElementTree.Element | None,
) -> tuple[str | None, AbstractStatus, tuple[PubMedAbstractSection, ...]]:
    abstract = content.find("./Abstract") if content is not None else None
    if abstract is None:
        return None, "missing", ()

    sections = tuple(
        PubMedAbstractSection(
            label=section.get("Label"),
            category=section.get("NlmCategory"),
            text=_text(section) or "",
        )
        for section in abstract.findall("./AbstractText")
    )
    abstract_text = " ".join(section.text for section in sections)
    status: AbstractStatus = "present" if abstract_text.strip() else "empty"
    return abstract_text, status, sections


def _authors(
    record: ElementTree.Element,
    content: ElementTree.Element | None,
    book: ElementTree.Element | None,
) -> tuple[PubMedAuthor, ...]:
    author_list = content.find("./AuthorList") if content is not None else None
    if author_list is None and book is not None:
        author_list = book.find("./AuthorList")
    if author_list is None:
        author_list = record.find(".//AuthorList")
    if author_list is None:
        return ()

    authors = []
    for author in author_list.findall("./Author"):
        authors.append(
            PubMedAuthor(
                last_name=_text(author.find("./LastName")),
                fore_name=_text(author.find("./ForeName")),
                initials=_text(author.find("./Initials")),
                suffix=_text(author.find("./Suffix")),
                collective_name=_text(author.find("./CollectiveName")),
                identifiers=tuple(
                    PubMedAuthorIdentifier(
                        source=identifier.get("Source"),
                        identifier=_text(identifier),
                    )
                    for identifier in author.findall("./Identifier")
                ),
            )
        )
    authors.extend(
        PubMedAuthor(
            last_name=None,
            fore_name=None,
            initials=None,
            suffix=None,
            collective_name=_text(collective_name),
            identifiers=(),
        )
        for collective_name in author_list.findall("./CollectiveName")
    )
    return tuple(authors)


def _doi(record: ElementTree.Element) -> str | None:
    for article_id in record.findall(".//ArticleId"):
        if article_id.get("IdType", "").casefold() == "doi":
            value = _text(article_id)
            if value and value.strip():
                return value
    for location in record.findall(".//ELocationID"):
        if location.get("EIdType", "").casefold() == "doi":
            value = _text(location)
            if value and value.strip():
                return value
    return None


def _mesh_headings(
    record: ElementTree.Element,
) -> tuple[PubMedMeshHeading, ...]:
    headings = []
    for heading in record.findall(".//MeshHeadingList/MeshHeading"):
        descriptor = heading.find("./DescriptorName")
        headings.append(
            PubMedMeshHeading(
                descriptor_ui=descriptor.get("UI") if descriptor is not None else None,
                descriptor_name=_text(descriptor),
                descriptor_major_topic=(
                    descriptor.get("MajorTopicYN")
                    if descriptor is not None
                    else None
                ),
                qualifiers=tuple(
                    PubMedMeshQualifier(
                        ui=qualifier.get("UI"),
                        name=_text(qualifier),
                        major_topic=qualifier.get("MajorTopicYN"),
                    )
                    for qualifier in heading.findall("./QualifierName")
                ),
            )
        )
    return tuple(headings)


def _publication_types(
    record: ElementTree.Element,
) -> tuple[PubMedPublicationType, ...]:
    return tuple(
        PubMedPublicationType(
            ui=publication_type.get("UI"),
            name=_text(publication_type),
            major_topic=publication_type.get("MajorTopicYN"),
        )
        for publication_type in record.findall(
            ".//PublicationTypeList/PublicationType"
        )
    )


def _parse_record(
    record: ElementTree.Element,
    *,
    source_run_id: str,
    source_batch_id: str,
) -> PubMedArticleRecord:
    is_book = record.tag == "PubmedBookArticle"
    book_document = record.find("./BookDocument") if is_book else None
    medline_citation = record.find("./MedlineCitation") if not is_book else None
    content = (
        book_document
        if is_book
        else medline_citation.find("./Article")
        if medline_citation is not None
        else None
    )
    pmid_element = (
        book_document.find("./PMID")
        if book_document is not None
        else medline_citation.find("./PMID")
        if medline_citation is not None
        else None
    )
    pmid = _text(pmid_element)
    if pmid is None or not pmid.strip().isdigit():
        raise PubMedParseError(
            f"{record.tag} record is missing a valid numeric PMID."
        )
    pmid = pmid.strip()

    book = book_document.find("./Book") if book_document is not None else None
    title = _text(content.find("./ArticleTitle")) if content is not None else None
    book_title = _text(book.find("./BookTitle")) if book is not None else None
    if title is None and is_book:
        title = book_title
    journal = content.find("./Journal") if content is not None else None
    journal_title = _text(journal.find("./Title")) if journal is not None else None
    abstract_text, abstract_status, abstract_sections = _abstract(content)

    return PubMedArticleRecord(
        pmid=pmid,
        title=title,
        abstract_text=abstract_text,
        abstract_status=abstract_status,
        abstract_sections=abstract_sections,
        journal_title=journal_title,
        book_title=book_title,
        doi=_doi(record),
        publication_dates=_publication_dates(
            record,
            content if not is_book else None,
            book,
            is_book=is_book,
        ),
        authors=_authors(record, content, book),
        mesh_headings=_mesh_headings(record),
        publication_types=_publication_types(record),
        source_run_id=source_run_id,
        source_batch_id=source_batch_id,
    )


def parse_efetch_xml(
    raw_xml: bytes | str,
    *,
    source_run_id: str,
    source_batch_id: str,
) -> tuple[PubMedArticleRecord, ...]:
    """Parse one EFetch XML batch, rejecting a batch containing bad records."""
    result = parse_efetch_xml_with_issues(
        raw_xml,
        source_run_id=source_run_id,
        source_batch_id=source_batch_id,
    )
    if result.issues:
        issue = result.issues[0]
        raise PubMedParseError(
            f"Record {issue.record_index} in source batch {source_batch_id}: "
            f"{issue.message}"
        )
    return result.records


def parse_efetch_xml_with_issues(
    raw_xml: bytes | str,
    *,
    source_run_id: str,
    source_batch_id: str,
) -> PubMedBatchParseResult:
    """Keep good records from one batch and return recoverable record errors."""
    if not source_run_id.strip():
        raise ValueError("source_run_id must be non-empty.")
    if not source_batch_id.strip():
        raise ValueError("source_batch_id must be non-empty.")
    try:
        root = ElementTree.fromstring(raw_xml)
    except ElementTree.ParseError as error:
        raise PubMedParseError("EFetch response is not well-formed XML.") from error
    if root.tag != "PubmedArticleSet":
        raise PubMedParseError("EFetch XML root must be PubmedArticleSet.")

    elements = tuple(
        element
        for element in root
        if element.tag in {"PubmedArticle", "PubmedBookArticle"}
    )
    records: list[PubMedArticleRecord] = []
    issues: list[PubMedRecordParseIssue] = []
    seen_pmids: set[str] = set()
    for record_index, element in enumerate(elements, start=1):
        try:
            record = _parse_record(
                element,
                source_run_id=source_run_id,
                source_batch_id=source_batch_id,
            )
        except PubMedParseError as error:
            issues.append(
                PubMedRecordParseIssue(
                    record_index=record_index,
                    code="invalid_article_record",
                    message=str(error),
                )
            )
            continue
        if record.pmid in seen_pmids:
            issues.append(
                PubMedRecordParseIssue(
                    record_index=record_index,
                    code="duplicate_pmid",
                    message=(
                        f"Duplicate PMID {record.pmid}; the first valid "
                        "record in source order was retained."
                    ),
                )
            )
            continue
        seen_pmids.add(record.pmid)
        records.append(record)
    return PubMedBatchParseResult(
        records=tuple(records),
        issues=tuple(issues),
    )
