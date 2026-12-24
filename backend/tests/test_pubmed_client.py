import unittest
from unittest.mock import Mock, call, patch

import requests

from data_engineering.pubmed.client import (
    EFETCH_URL,
    ESEARCH_URL,
    NCBIClient,
    NCBIConfig,
    NCBIRequestError,
    NCBIResponseError,
    _RateLimiter,
)
from data_engineering.pubmed.xml_inspection import (
    XMLInspectionError,
    inspect_efetch_xml,
)


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None, content=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content if content is not None else payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class NCBIClientTests(unittest.TestCase):
    def make_client(self, *, api_key=None, max_retries=3, backoff=0):
        config = NCBIConfig(
            tool="evidencehub-test",
            email="test-contact",
            api_key=api_key,
            timeout_seconds=5,
            max_retries=max_retries,
            backoff_base_seconds=backoff,
        )
        client = NCBIClient(config)
        client._rate_limiter.wait = Mock()
        self.addCleanup(client.close)
        return client

    def test_esearch_parameters_and_parses_ids_without_api_key(self):
        client = self.make_client()
        client._session.get = Mock(
            return_value=FakeResponse(
                {"esearchresult": {"count": "14", "idlist": ["1001", "1002"]}}
            )
        )

        result = client.esearch("BRCA1[Title/Abstract]", retmax=2)

        self.assertEqual(result.count, 14)
        self.assertEqual(result.pmids, ["1001", "1002"])
        args, kwargs = client._session.get.call_args
        self.assertEqual(args[0], ESEARCH_URL)
        self.assertEqual(
            kwargs["params"],
            {
                "db": "pubmed",
                "term": "BRCA1[Title/Abstract]",
                "retmode": "json",
                "retmax": 2,
                "retstart": 0,
                "tool": "evidencehub-test",
                "email": "test-contact",
            },
        )
        self.assertNotIn("api_key", kwargs["params"])
        self.assertEqual(kwargs["timeout"], 5)

    def test_esearch_includes_configured_api_key(self):
        client = self.make_client(api_key="mock-api-key")
        client._session.get = Mock(
            return_value=FakeResponse(
                {"esearchresult": {"count": "0", "idlist": []}}
            )
        )

        client.esearch("not-a-real-query", retmax=5)

        params = client._session.get.call_args.kwargs["params"]
        self.assertEqual(params["api_key"], "mock-api-key")

    def test_efetch_uses_endpoint_and_returns_xml_bytes(self):
        client = self.make_client(api_key="mock-api-key")
        xml = (
            b"<PubmedArticleSet><PubmedArticle><MedlineCitation>"
            b"<PMID>12345</PMID><Article><Abstract>"
            b"<AbstractText>Example abstract.</AbstractText>"
            b"</Abstract></Article></MedlineCitation></PubmedArticle>"
            b"</PubmedArticleSet>"
        )
        client._session.get = Mock(
            return_value=FakeResponse({}, content=xml)
        )

        result = client.efetch(["12345"])

        self.assertEqual(result, xml)
        args, kwargs = client._session.get.call_args
        self.assertEqual(args[0], EFETCH_URL)
        self.assertEqual(
            kwargs["params"],
            {
                "db": "pubmed",
                "id": "12345",
                "retmode": "xml",
                "tool": "evidencehub-test",
                "email": "test-contact",
                "api_key": "mock-api-key",
            },
        )
        self.assertEqual(kwargs["timeout"], 5)
        client._rate_limiter.wait.assert_called_once()

    def test_efetch_handles_empty_pmids_without_request(self):
        client = self.make_client()
        client._session.get = Mock()

        self.assertEqual(client.efetch([]), b"")
        client._session.get.assert_not_called()

    def test_efetch_validates_pmid_values_and_configured_batch_size(self):
        client = self.make_client()
        client.config = NCBIConfig(
            tool="evidencehub-test",
            email="test-contact",
            efetch_batch_size=2,
        )
        client._session.get = Mock()

        with self.assertRaises(ValueError):
            client.efetch(["123", "456", "789"])
        with self.assertRaises(ValueError):
            client.efetch(["123", "not-a-pmid"])
        client._session.get.assert_not_called()

    def test_efetch_rejects_malformed_xml(self):
        client = self.make_client()
        client._session.get = Mock(
            return_value=FakeResponse({}, content=b"<PubmedArticleSet>")
        )

        with self.assertRaises(NCBIResponseError):
            client.efetch(["12345"])

    def test_empty_results_are_valid(self):
        client = self.make_client()
        client._session.get = Mock(
            return_value=FakeResponse(
                {"esearchresult": {"count": "0", "idlist": []}}
            )
        )

        result = client.esearch("no-match", retmax=5)

        self.assertEqual(result.count, 0)
        self.assertEqual(result.pmids, [])

    def test_malformed_json_and_result_structures_raise_response_error(self):
        malformed_payloads = (
            FakeResponse(ValueError("invalid json")),
            FakeResponse([]),
            FakeResponse({"unexpected": {}}),
            FakeResponse({"esearchresult": {"count": "many", "idlist": []}}),
            FakeResponse({"esearchresult": {"count": "1", "idlist": [123]}}),
        )
        for response in malformed_payloads:
            with self.subTest(response=response):
                client = self.make_client()
                client._session.get = Mock(return_value=response)
                with self.assertRaises(NCBIResponseError):
                    client.esearch("query", retmax=5)
                client.close()

    def test_retry_after_429_and_server_error_then_succeed(self):
        client = self.make_client(api_key="mock-api-key", max_retries=2, backoff=1)
        client._session.get = Mock(
            side_effect=[
                FakeResponse({}, status_code=429, headers={"Retry-After": "4"}),
                FakeResponse({}, status_code=503),
                FakeResponse({"esearchresult": {"count": "1", "idlist": ["2001"]}}),
            ]
        )
        with (
            patch("data_engineering.pubmed.client.time.sleep") as sleep,
            self.assertLogs(
                "data_engineering.pubmed.client",
                level="WARNING",
            ) as captured_logs,
        ):
            result = client.esearch("query", retmax=1)

        self.assertEqual(result.pmids, ["2001"])
        self.assertEqual(client._session.get.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(4.0), call(2)])
        self.assertNotIn("mock-api-key", "\n".join(captured_logs.output))

    def test_timeout_is_retried_and_nonretryable_client_error_is_not(self):
        client = self.make_client(max_retries=1, backoff=0)
        client._session.get = Mock(
            side_effect=[
                requests.Timeout(),
                FakeResponse({"esearchresult": {"count": "0", "idlist": []}}),
            ]
        )
        with patch("data_engineering.pubmed.client.time.sleep"):
            result = client.esearch("query", retmax=1)
        self.assertEqual(result.count, 0)
        self.assertEqual(client._session.get.call_count, 2)

        client._session.get = Mock(return_value=FakeResponse({}, status_code=400))
        with self.assertRaises(NCBIRequestError):
            client.esearch("query", retmax=1)
        self.assertEqual(client._session.get.call_count, 1)

    def test_exhausted_retries_raise_clear_error(self):
        client = self.make_client(max_retries=2, backoff=0)
        client._session.get = Mock(return_value=FakeResponse({}, status_code=500))

        with self.assertRaisesRegex(NCBIRequestError, "HTTP 500 after 3 attempts"):
            client.esearch("query", retmax=1)
        self.assertEqual(client._session.get.call_count, 3)

    def test_rate_limiter_spaces_requests_and_uses_api_key_rate(self):
        clock = [0.0]

        def fake_sleep(seconds):
            clock[0] += seconds

        limiter = _RateLimiter(3)
        with (
            patch("data_engineering.pubmed.client.time.monotonic", side_effect=lambda: clock[0]),
            patch("data_engineering.pubmed.client.time.sleep", side_effect=fake_sleep),
        ):
            limiter.wait()
            limiter.wait()

        self.assertAlmostEqual(clock[0], 1 / 3)
        self.assertAlmostEqual(_RateLimiter(10)._interval, 0.1)

    def test_inspection_counts_records_extracts_pmids_and_tracks_abstract_status(self):
        xml = b"""<?xml version="1.0"?>
        <PubmedArticleSet>
          <PubmedArticle>
            <MedlineCitation><PMID>101</PMID><Article>
              <Abstract><AbstractText>First abstract.</AbstractText></Abstract>
            </Article></MedlineCitation>
          </PubmedArticle>
          <PubmedArticle>
            <MedlineCitation><PMID>102</PMID><Article>
              <Abstract><AbstractText> </AbstractText></Abstract>
            </Article></MedlineCitation>
          </PubmedArticle>
          <PubmedArticle>
            <MedlineCitation><PMID>103</PMID><Article />
          </MedlineCitation></PubmedArticle>
        </PubmedArticleSet>
        """

        result = inspect_efetch_xml(xml)

        self.assertEqual(result.record_count, 3)
        self.assertEqual([record.pmid for record in result.records], ["101", "102", "103"])
        self.assertEqual(result.records_with_abstracts, 1)
        self.assertEqual(result.records_without_abstracts, 2)
        self.assertEqual(result.records_with_empty_abstracts, 1)
        self.assertEqual(
            [record.abstract_status for record in result.records],
            ["present", "empty", "missing"],
        )

    def test_inspection_rejects_malformed_xml_wrong_root_and_missing_pmid(self):
        invalid_documents = (
            b"<PubmedArticleSet>",
            b"<UnexpectedRoot />",
            b"<PubmedArticleSet><PubmedArticle /></PubmedArticleSet>",
        )
        for document in invalid_documents:
            with self.subTest(document=document):
                with self.assertRaises(XMLInspectionError):
                    inspect_efetch_xml(document)

    def test_inspection_counts_missing_and_empty_publication_dates(self):
        xml = b"""<PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>201</PMID><Article>
            <Journal><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>202</PMID><Article>
            <Journal><JournalIssue><PubDate /></JournalIssue></Journal>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>203</PMID><Article /></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>"""

        result = inspect_efetch_xml(xml)

        self.assertEqual(
            [record.publication_date_status for record in result.records],
            ["present", "missing", "missing"],
        )
        self.assertEqual(result.records_without_publication_dates, 2)


if __name__ == "__main__":
    unittest.main()
