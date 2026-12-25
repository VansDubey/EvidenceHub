from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .core.config import get_cors_origins
from .core.logging import (
    RequestLoggingMiddleware,
    configure_logging,
    register_exception_handlers,
)
from .database import check_database_connection, get_db
from .routers.articles import router as articles_router
from .routers.auth import router as auth_router
from .routers.dossiers import router as dossiers_router
from .routers.quality import router as quality_router
from .routers.topics import router as topics_router

logger = configure_logging()

app = FastAPI(
    title="EvidenceHub",
    description="Biomedical literature research evidence platform.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestLoggingMiddleware)
register_exception_handlers(app)

app.include_router(auth_router)
app.include_router(articles_router)
app.include_router(dossiers_router)
app.include_router(quality_router)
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
        logger.error("database_health_check_failed")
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
        logger.error("database_session_health_check_failed")
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable"},
        ) from error

    return {"status": "connected"}
