from dataclasses import dataclass


@dataclass(frozen=True)
class PubMedTopic:
    """Search configuration for one EvidenceHub research topic."""

    key: str
    label: str
    query: str


PUBMED_TOPICS = (
    PubMedTopic(
        key="brca1",
        label="BRCA1 - Hereditary breast and ovarian cancer",
        query=(
            'BRCA1[Title/Abstract] AND ('
            '"breast cancer"[Title/Abstract] OR '
            '"ovarian cancer"[Title/Abstract] OR '
            '"hereditary breast and ovarian cancer"[Title/Abstract] OR '
            '"Breast Neoplasms"[MeSH Terms] OR '
            '"Ovarian Neoplasms"[MeSH Terms])'
        ),
    ),
    PubMedTopic(
        key="tp53",
        label="TP53 - Li-Fraumeni syndrome",
        query=(
            '(TP53[Title/Abstract] OR '
            '"tumor protein p53"[Title/Abstract]) AND ('
            '"Li-Fraumeni syndrome"[Title/Abstract] OR '
            '"Li-Fraumeni Syndrome"[MeSH Terms])'
        ),
    ),
    PubMedTopic(
        key="cftr",
        label="CFTR - Cystic fibrosis",
        query=(
            '(CFTR[Title/Abstract] OR '
            '"cystic fibrosis transmembrane conductance regulator"[Title/Abstract]) AND ('
            '"cystic fibrosis"[Title/Abstract] OR '
            '"Cystic Fibrosis"[MeSH Terms])'
        ),
    ),
    PubMedTopic(
        key="hbb",
        label="HBB - Sickle cell disease",
        query=(
            '(HBB[Title/Abstract] OR '
            '"hemoglobin subunit beta"[Title/Abstract]) AND ('
            '"sickle cell disease"[Title/Abstract] OR '
            '"Sickle Cell Disease"[MeSH Terms])'
        ),
    ),
    PubMedTopic(
        key="egfr",
        label="EGFR - Non-small cell lung cancer",
        query=(
            '(EGFR[Title/Abstract] OR '
            '"epidermal growth factor receptor"[Title/Abstract]) AND ('
            '"non-small cell lung cancer"[Title/Abstract] OR '
            'NSCLC[Title/Abstract] OR '
            '"Carcinoma, Non-Small-Cell Lung"[MeSH Terms])'
        ),
    ),
)
