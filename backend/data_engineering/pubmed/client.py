from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import requests
from dotenv import load_dotenv

from .xml_inspection import XMLInspectionError, inspect_efetch_xml

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
MAX_ESEARCH_RETMAX = 1000
DEFAULT_EFETCH_BATCH_SIZE = 200
logger = logging.getLogger(__name__)


class NCBIError(RuntimeError):
    """Base error for NCBI client failures."""


class NCBIConfigurationError(NCBIError):
    """Raised when required NCBI configuration is missing or invalid."""


class NCBIRequestError(NCBIError):
    """Raised when an NCBI HTTP request fails."""


class NCBIResponseError(NCBIError):
    """Raised when NCBI returns a response the client cannot use."""


@dataclass(frozen=True)
class NCBIConfig:
    tool: str
    email: str
    api_key: str | None = None
    timeout_seconds: float = 20.0
    max_retries: int = 3
    backoff_base_seconds: float = 1.0
    efetch_batch_size: int = DEFAULT_EFETCH_BATCH_SIZE

    @classmethod
    def from_environment(cls) -> NCBIConfig:
        """Load NCBI settings from the root .env and process environment."""
        project_root = Path(__file__).resolve().parents[3]
        load_dotenv(project_root / ".env")

        tool = os.getenv("NCBI_TOOL", "").strip()
        email = os.getenv("NCBI_EMAIL", "").strip()
        if not tool:
            raise NCBIConfigurationError("NCBI_TOOL must be set.")
        if not email:
            raise NCBIConfigurationError("NCBI_EMAIL must be set.")

        try:
            timeout_seconds = float(os.getenv("NCBI_REQUEST_TIMEOUT_SECONDS", "20"))
            max_retries = int(os.getenv("NCBI_MAX_RETRIES", "3"))
            backoff_base_seconds = float(
                os.getenv("NCBI_RETRY_BACKOFF_BASE_SECONDS", "1")
            )
            efetch_batch_size = int(
                os.getenv("NCBI_EFETCH_BATCH_SIZE", str(DEFAULT_EFETCH_BATCH_SIZE))
            )
        except ValueError:
            raise NCBIConfigurationError(
                "NCBI timeout, retry count, and backoff settings must be numeric."
            ) from None

        if timeout_seconds <= 0:
            raise NCBIConfigurationError(
                "NCBI_REQUEST_TIMEOUT_SECONDS must be greater than zero."
            )
        if max_retries < 0:
            raise NCBIConfigurationError("NCBI_MAX_RETRIES cannot be negative.")
        if backoff_base_seconds < 0:
            raise NCBIConfigurationError(
                "NCBI_RETRY_BACKOFF_BASE_SECONDS cannot be negative."
            )
        if efetch_batch_size < 1:
            raise NCBIConfigurationError("NCBI_EFETCH_BATCH_SIZE must be positive.")

        api_key = os.getenv("NCBI_API_KEY", "").strip() or None
        return cls(
            tool=tool,
            email=email,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            backoff_base_seconds=backoff_base_seconds,
            efetch_batch_size=efetch_batch_size,
        )


@dataclass
class ESearchResult:
    count: int
    pmids: list[str]


class _RateLimiter:
    """Space request starts according to NCBI's per-client rate limit."""

    def __init__(self, requests_per_second: int) -> None:
        self._interval = 1.0 / requests_per_second
        self._last_request_at: float | None = None
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if self._last_request_at is not None:
                delay = self._interval - (now - self._last_request_at)
                if delay > 0:
                    time.sleep(delay)
            self._last_request_at = time.monotonic()


class NCBIClient:
    def __init__(self, config: NCBIConfig) -> None:
        self.config = config
        self._session = requests.Session()
        requests_per_second = 10 if config.api_key else 3
        self._rate_limiter = _RateLimiter(requests_per_second)

    def close(self) -> None:
        self._session.close()

    def esearch(
        self,
        query: str,
        *,
        retmax: int = 20,
        retstart: int = 0,
    ) -> ESearchResult:
        """Search PubMed and return its total match count and requested PMIDs."""
        if not query.strip():
            raise ValueError("The PubMed query cannot be empty.")
        if (
            isinstance(retmax, bool)
            or not isinstance(retmax, int)
            or not 0 <= retmax <= MAX_ESEARCH_RETMAX
        ):
            raise ValueError(
                f"retmax must be between 0 and {MAX_ESEARCH_RETMAX}."
            )
        if (
            isinstance(retstart, bool)
            or not isinstance(retstart, int)
            or retstart < 0
        ):
            raise ValueError("retstart cannot be negative.")

        params: dict[str, str | int] = {
            "db": "pubmed",
            "term": query,
            "retmode": "json",
            "retmax": retmax,
            "retstart": retstart,
            "tool": self.config.tool,
            "email": self.config.email,
        }
        if self.config.api_key:
            params["api_key"] = self.config.api_key

        response = self._get(ESEARCH_URL, params)
        try:
            payload = response.json()
        except ValueError:
            raise NCBIResponseError(
                "NCBI returned a response that was not valid JSON."
            ) from None

        return self._parse_esearch_response(payload, retmax)

    def efetch(self, pmids: Sequence[str]) -> bytes:
        """Fetch one bounded batch of PubMed records as their original XML bytes."""
        if not pmids:
            return b""
        if isinstance(pmids, (str, bytes)):
            raise ValueError("pmids must be a sequence of PMID strings.")
        if len(pmids) > self.config.efetch_batch_size:
            raise ValueError(
                "PMID batch has "
                f"{len(pmids)} items; configured maximum is "
                f"{self.config.efetch_batch_size}."
            )
        if any(not isinstance(pmid, str) or not pmid.isdigit() for pmid in pmids):
            raise ValueError("Every PMID must be a non-empty numeric string.")

        params: dict[str, str] = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "xml",
            "tool": self.config.tool,
            "email": self.config.email,
        }
        if self.config.api_key:
            params["api_key"] = self.config.api_key

        response = self._get(EFETCH_URL, params)
        raw_xml = response.content
        try:
            inspect_efetch_xml(raw_xml)
        except XMLInspectionError as error:
            raise NCBIResponseError(str(error)) from error
        return raw_xml

    def _get(self, url: str, params: dict[str, str | int]) -> requests.Response:
        for attempt in range(self.config.max_retries + 1):
            self._rate_limiter.wait()
            try:
                response = self._session.get(
                    url,
                    params=params,
                    timeout=self.config.timeout_seconds,
                )
            except (requests.Timeout, requests.ConnectionError) as error:
                if attempt == self.config.max_retries:
                    raise NCBIRequestError(
                        "NCBI request failed after retries due to a network "
                        f"or timeout error ({type(error).__name__})."
                    ) from None
                delay = self._backoff_delay(attempt)
                logger.warning(
                    "NCBI network error (%s); retrying in %.2f seconds "
                    "(retry %d/%d).",
                    type(error).__name__,
                    delay,
                    attempt + 1,
                    self.config.max_retries,
                )
                time.sleep(delay)
                continue
            except requests.RequestException as error:
                raise NCBIRequestError(
                    f"NCBI request could not be made ({type(error).__name__})."
                ) from None

            status_code = response.status_code
            is_retryable = status_code == 429 or 500 <= status_code < 600
            if is_retryable:
                if attempt == self.config.max_retries:
                    raise NCBIRequestError(
                        f"NCBI returned HTTP {status_code} after "
                        f"{attempt + 1} attempts."
                    )
                delay = self._backoff_delay(attempt, response)
                logger.warning(
                    "NCBI returned HTTP %d; retrying in %.2f seconds "
                    "(retry %d/%d).",
                    status_code,
                    delay,
                    attempt + 1,
                    self.config.max_retries,
                )
                time.sleep(delay)
                continue

            if status_code >= 400:
                raise NCBIRequestError(f"NCBI returned HTTP {status_code}.")
            return response

        raise NCBIRequestError("NCBI request failed unexpectedly.")

    def _backoff_delay(
        self,
        attempt: int,
        response: requests.Response | None = None,
    ) -> float:
        delay = self.config.backoff_base_seconds * (2**attempt)
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    pass
        return delay

    @staticmethod
    def _parse_esearch_response(payload: Any, retmax: int) -> ESearchResult:
        if not isinstance(payload, dict):
            raise NCBIResponseError("NCBI JSON response must be an object.")

        result = payload.get("esearchresult")
        if not isinstance(result, dict):
            raise NCBIResponseError("NCBI JSON response is missing esearchresult.")

        raw_count = result.get("count")
        if isinstance(raw_count, bool) or not isinstance(raw_count, (str, int)):
            raise NCBIResponseError("NCBI ESearch response has an invalid count.")
        try:
            count = int(raw_count)
        except ValueError:
            raise NCBIResponseError(
                "NCBI ESearch response has an invalid count."
            ) from None
        if count < 0:
            raise NCBIResponseError("NCBI ESearch response has a negative count.")

        raw_pmids = result.get("idlist")
        if not isinstance(raw_pmids, list) or any(
            not isinstance(pmid, str) or not pmid.isdigit()
            for pmid in raw_pmids
        ):
            raise NCBIResponseError("NCBI ESearch response has an invalid idlist.")
        if len(raw_pmids) > retmax or len(raw_pmids) > count:
            raise NCBIResponseError(
                "NCBI ESearch response returned more PMIDs than requested or counted."
            )

        return ESearchResult(count=count, pmids=raw_pmids)
