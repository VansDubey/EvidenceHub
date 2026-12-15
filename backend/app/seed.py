"""Insert or verify clearly synthetic local-development seed records."""

import os
from typing import Any, TypeVar

from pwdlib import PasswordHash
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .database import SessionLocal, engine
from .models import Article, ArticleTopic, Base, MeshTerm, Topic, User


ModelT = TypeVar("ModelT", bound=Base)
PASSWORD_HASHER = PasswordHash.recommended()

TOPIC_DATA = (
    {
        "gene_name": "BRCA1",
        "disease_name": "Hereditary breast and ovarian cancer",
        "description": "Approved EvidenceHub topic for local seed testing.",
    },
    {
        "gene_name": "TP53",
        "disease_name": "Li-Fraumeni syndrome",
        "description": "Approved EvidenceHub topic for local seed testing.",
    },
    {
        "gene_name": "CFTR",
        "disease_name": "Cystic fibrosis",
        "description": "Approved EvidenceHub topic for local seed testing.",
    },
    {
        "gene_name": "HBB",
        "disease_name": "Sickle cell disease",
        "description": "Approved EvidenceHub topic for local seed testing.",
    },
    {
        "gene_name": "EGFR",
        "disease_name": "Non-small cell lung cancer",
        "description": "Approved EvidenceHub topic for local seed testing.",
    },
)

SYNTHETIC_ABSTRACT = (
    "Synthetic placeholder only. This is not a PubMed record and contains no "
    "real biomedical findings. It exists solely to test the EvidenceHub "
    "database seed."
)

ARTICLE_DATA = (
    {
        "pmid": "TEST-0001",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "BRCA1 topic fixture TEST-0001"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
    {
        "pmid": "TEST-0002",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "TP53 topic fixture TEST-0002"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
    {
        "pmid": "TEST-0003",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "CFTR topic fixture TEST-0003"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
    {
        "pmid": "TEST-0004",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "HBB topic fixture TEST-0004"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
    {
        "pmid": "TEST-0005",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "EGFR topic fixture TEST-0005"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
    {
        "pmid": "TEST-0006",
        "title": (
            "[SYNTHETIC TEST DATA - NOT A PUBMED RECORD] "
            "Cross-topic link fixture TEST-0006"
        ),
        "abstract": SYNTHETIC_ABSTRACT,
        "journal": None,
        "publication_date": None,
        "doi": None,
    },
)

MESH_TERM_DATA = (
    {
        "descriptor_ui": "TEST-MESH-0001",
        "term": "Synthetic test term - hereditary cancer topic",
    },
    {
        "descriptor_ui": "TEST-MESH-0002",
        "term": "Synthetic test term - genetic disorder topic",
    },
    {
        "descriptor_ui": "TEST-MESH-0003",
        "term": "Synthetic test term - lung cancer topic",
    },
)

ARTICLE_TOPIC_DATA = (
    ("TEST-0001", "BRCA1", "Hereditary breast and ovarian cancer"),
    ("TEST-0002", "TP53", "Li-Fraumeni syndrome"),
    ("TEST-0003", "CFTR", "Cystic fibrosis"),
    ("TEST-0004", "HBB", "Sickle cell disease"),
    ("TEST-0005", "EGFR", "Non-small cell lung cancer"),
    ("TEST-0006", "BRCA1", "Hereditary breast and ovarian cancer"),
    ("TEST-0006", "TP53", "Li-Fraumeni syndrome"),
)


def _insert_or_get(
    session: Session,
    model: type[ModelT],
    values: dict[str, Any],
    conflict_columns: tuple[str, ...],
    identity: dict[str, Any],
    verify_values: dict[str, Any] | None = None,
) -> ModelT:
    """Insert a seed row if missing, then verify its stored values."""
    statement = (
        pg_insert(model.__table__)
        .values(**values)
        .on_conflict_do_nothing(index_elements=list(conflict_columns))
    )
    session.execute(statement)

    record = session.scalar(select(model).filter_by(**identity))
    if record is None:
        raise RuntimeError(
            f"Could not retrieve the expected seed row from {model.__tablename__}."
        )

    fields_to_verify = values if verify_values is None else verify_values
    for column, expected_value in fields_to_verify.items():
        if getattr(record, column) != expected_value:
            raise RuntimeError(
                f"Existing seed data in {model.__tablename__} has a different "
                f"{column}; refusing to overwrite it."
            )

    return record


def _required_password(variable_name: str) -> str:
    password = os.getenv(variable_name)
    if password is None or not password.strip():
        raise RuntimeError(
            f"Set {variable_name} in the root .env before running the seed."
        )
    return password


def _seed_user(
    session: Session,
    *,
    name: str,
    email: str,
    role: str,
    password: str,
) -> User:
    normalized_email = email.strip().lower()

    differently_cased_user = session.scalar(
        select(User).where(func.lower(func.trim(User.email)) == normalized_email)
    )
    if differently_cased_user is not None and differently_cased_user.email != normalized_email:
        raise RuntimeError(
            "An existing seed user has a non-normalized email; refusing to create "
            "a possible duplicate."
        )

    encoded_password = PASSWORD_HASHER.hash(password)
    if not encoded_password.startswith("$argon2id$"):
        raise RuntimeError("The configured password hasher did not produce Argon2id.")

    user = _insert_or_get(
        session,
        User,
        {
            "name": name,
            "email": normalized_email,
            "password_hash": encoded_password,
            "role": role,
            "is_active": True,
        },
        ("email",),
        {"email": normalized_email},
        verify_values={
            "name": name,
            "email": normalized_email,
            "role": role,
            "is_active": True,
        },
    )

    if not user.password_hash.startswith("$argon2id$"):
        raise RuntimeError(
            "An existing seed user does not have an Argon2id password hash."
        )
    if not PASSWORD_HASHER.verify(password, user.password_hash):
        raise RuntimeError(
            "An existing seed user's password does not match the configured "
            "development password; refusing to change it."
        )

    return user


def seed_database() -> dict[str, int]:
    """Seed and verify the approved synthetic dataset in one transaction."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("The EvidenceHub seed requires the PostgreSQL database.")

    researcher_password = _required_password("EVIDENCEHUB_RESEARCHER_PASSWORD")
    approver_password = _required_password("EVIDENCEHUB_APPROVER_PASSWORD")

    session = SessionLocal()
    try:
        with session.begin():
            topics = {
                (data["gene_name"], data["disease_name"]): _insert_or_get(
                    session,
                    Topic,
                    data,
                    ("gene_name", "disease_name"),
                    {
                        "gene_name": data["gene_name"],
                        "disease_name": data["disease_name"],
                    },
                )
                for data in TOPIC_DATA
            }

            _seed_user(
                session,
                name="EvidenceHub Test Researcher",
                email="researcher@example.test",
                role="user",
                password=researcher_password,
            )
            _seed_user(
                session,
                name="EvidenceHub Test Approver",
                email="approver@example.test",
                role="approver",
                password=approver_password,
            )

            articles = {
                data["pmid"]: _insert_or_get(
                    session,
                    Article,
                    data,
                    ("pmid",),
                    {"pmid": data["pmid"]},
                )
                for data in ARTICLE_DATA
            }

            for data in MESH_TERM_DATA:
                _insert_or_get(
                    session,
                    MeshTerm,
                    data,
                    ("descriptor_ui",),
                    {"descriptor_ui": data["descriptor_ui"]},
                )

            for pmid, gene_name, disease_name in ARTICLE_TOPIC_DATA:
                article = articles[pmid]
                topic = topics[(gene_name, disease_name)]
                link_values = {
                    "article_id": article.id,
                    "topic_id": topic.id,
                    "relevance_score": None,
                }
                _insert_or_get(
                    session,
                    ArticleTopic,
                    link_values,
                    ("article_id", "topic_id"),
                    {
                        "article_id": article.id,
                        "topic_id": topic.id,
                    },
                )

        return {
            "topics": len(TOPIC_DATA),
            "users": 2,
            "articles": len(ARTICLE_DATA),
            "mesh_terms": len(MESH_TERM_DATA),
            "article_topics": len(ARTICLE_TOPIC_DATA),
        }
    finally:
        session.close()


def main() -> None:
    counts = seed_database()
    summary = ", ".join(f"{table}={count}" for table, count in counts.items())
    print("Seed complete (synthetic local test data only): " + summary)


if __name__ == "__main__":
    main()
