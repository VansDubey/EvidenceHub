import logging

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .database import check_database_connection, get_db
from .routers.articles import router as articles_router
from .routers.topics import router as topics_router

logger = logging.getLogger(__name__)

app = FastAPI(
    title="EvidenceHub",
    description="A biomedical research evidence platform.",
    version="0.1.0",
)

app.include_router(articles_router)
app.include_router(topics_router)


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


@app.get("/api/v1/database/session-health")
def read_database_session_health(db: Session = Depends(get_db)):
    """Verify a request-scoped database session can execute a query."""
    try:
        db.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as error:
        logger.exception("Database session health check failed")
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable"},
        ) from error

    return {"status": "connected"}
