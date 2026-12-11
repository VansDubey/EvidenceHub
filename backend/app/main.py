import logging

from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from .database import check_database_connection

logger = logging.getLogger(__name__)

app = FastAPI(
    title="EvidenceHub",
    description="A biomedical research evidence platform.",
    version="0.1.0",
)


@app.get("/")
def read_root():
    """Welcome users to EvidenceHub."""
    return {"message": "Welcome to EvidenceHub"}


@app.get("/health")
def read_health():
    """Report whether the application is running."""
    return {"status": "healthy"}


@app.get("/api/v1/health")
def read_versioned_health():
    """Provide a versioned health-check response."""
    return {"status": "healthy", "version": "v1"}


@app.get("/api/v1/database/health")
def read_database_health():
    """Check that the configured database accepts a simple query."""
    try:
        check_database_connection()
    except SQLAlchemyError as error:
        logger.exception("Database health check failed")
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable"},
        ) from error

    return {"status": "connected"}
