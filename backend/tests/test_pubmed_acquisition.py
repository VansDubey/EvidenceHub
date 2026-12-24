import hashlib
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

from data_engineering.pubmed.acquisition import _atomic_replace
from data_engineering.pubmed.acquisition import (
    AcquisitionError,
    acquire_pubmed,
)
from data_engineering.pubmed.client import NCBIRequestError
from data_engineering.pubmed.topics import PubMedTopic


class FakeClient:
    def __init__(
        self,
        results_by_query,
        *,
        batch_size=2,
        entry_dates=None,
        missing_publication_dates=None,
        fail_calls=None,
        fail_search_calls=None,
        count_mismatch_calls=None,
        page_overrides=None,
        omit_fetch_calls=None,
        malformed_fetch_calls=None,
        omitted_pmids=None,
    ):
        self.results_by_query = results_by_query
        self.config = SimpleNamespace(efetch_batch_size=batch_size)
        self.entry_dates = entry_dates or {}
        self.missing_publication_dates = set(missing_publication_dates or ())
        self.fail_calls = set(fail_calls or ())
        self.fail_search_calls = set(fail_search_calls or ())
        self.count_mismatch_calls = set(count_mismatch_calls or ())
        self.page_overrides = page_overrides or {}
        self.omit_fetch_calls = set(omit_fetch_calls or ())
        self.malformed_fetch_calls = set(malformed_fetch_calls or ())
        self.omitted_pmids = set(omitted_pmids or ())
        self.esearch_calls = []
        self.efetch_calls = []
        self.efetch_responses = []

    def esearch(self, query, *, retmax=20, retstart=0):
        self.esearch_calls.append((query, retmax, retstart))
        call_number = len(self.esearch_calls)
        if call_number in self.fail_search_calls:
            raise NCBIRequestError("Mock interrupted ESearch.")
        base_query = next(
            candidate
            for candidate in self.results_by_query
            if query == candidate or query.startswith(f"({candidate}) AND (")
        )
        pmids = list(self.results_by_query[base_query])

        if "[EDAT]" in query:
            import re

            match = re.search(
                r"(\d{4}/\d{2}/\d{2})\[EDAT\] : "
                r"(\d{4}/\d{2}/\d{2})\[EDAT\]",
                query,
            )
            self.assert_date_range = match is not None
            if match is None:
                raise AssertionError("Expected an EDAT date range.")
            start = date.fromisoformat(match.group(1).replace("/", "-"))
            end = date.fromisoformat(match.group(2).replace("/", "-"))
            pmids = [
                pmid
                for pmid in pmids
                if start <= self.entry_dates[pmid] <= end
            ]

        if retmax == 0:
            return SimpleNamespace(count=len(pmids), pmids=[])
        if call_number in self.page_overrides:
            page_pmids = self.page_overrides[call_number]
        else:
            page_pmids = pmids[retstart : retstart + retmax]
        count = len(pmids) + (call_number in self.count_mismatch_calls)
        return SimpleNamespace(
            count=count,
            pmids=page_pmids,
        )

    def efetch(self, pmids):
        self.efetch_calls.append(list(pmids))
        call_number = len(self.efetch_calls)
        if call_number in self.fail_calls:
            raise NCBIRequestError("Mock transient fetch failure.")
        if call_number in self.malformed_fetch_calls:
            return b"<PubmedArticleSet>"

        root = ElementTree.Element("PubmedArticleSet")
        returned_pmids = (
            [pmid for pmid in pmids if pmid not in self.omitted_pmids]
            if call_number in self.omit_fetch_calls
            else pmids
        )
        for pmid in returned_pmids:
            record = ElementTree.SubElement(root, "PubmedArticle")
            citation = ElementTree.SubElement(record, "MedlineCitation")
            ElementTree.SubElement(citation, "PMID").text = pmid
            article = ElementTree.SubElement(citation, "Article")
            if pmid not in self.missing_publication_dates:
                journal = ElementTree.SubElement(article, "Journal")
                issue = ElementTree.SubElement(journal, "JournalIssue")
                pub_date = ElementTree.SubElement(issue, "PubDate")
                ElementTree.SubElement(pub_date, "Year").text = "2024"
            abstract = ElementTree.SubElement(article, "Abstract")
            ElementTree.SubElement(abstract, "AbstractText").text = (
                f"Mock abstract for {pmid}."
            )
        raw_xml = ElementTree.tostring(root, encoding="utf-8")
        self.efetch_responses.append(raw_xml)
        return raw_xml


class ShortPageClient(FakeClient):
    def esearch(self, query, *, retmax=20, retstart=0):
        result = super().esearch(query, retmax=retmax, retstart=retstart)
        if retmax > 0 and retstart == 2:
            result.pmids = result.pmids[:1]
        return result


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.output_root = Path(self.temp_dir.name) / "raw"

    def test_atomic_manifest_replace_retries_transient_permission_error(self):
        destination = Path(self.temp_dir.name) / "manifest.json"
        destination.write_bytes(b"old")
        real_replace = os.replace
        replace_calls = 0

        def replace_with_retry(source, target):
            nonlocal replace_calls
            replace_calls += 1
            if replace_calls == 1:
                raise PermissionError("temporarily locked")
            return real_replace(source, target)

        with (
            patch(
                "data_engineering.pubmed.acquisition.os.replace",
                side_effect=replace_with_retry,
            ) as replace,
            patch("data_engineering.pubmed.acquisition.time.sleep") as sleep,
        ):
            _atomic_replace(destination, b"new")

        self.assertEqual(destination.read_bytes(), b"new")
        self.assertEqual(replace.call_count, 2)
        sleep.assert_called_once_with(0.1)

    def test_pagination_deduplication_batching_raw_xml_and_resume(self):
        topic_a = PubMedTopic("a", "Topic A", "query-a")
        topic_b = PubMedTopic("b", "Topic B", "query-b")
        client = FakeClient({"query-a": ["101", "102", "103"], "query-b": ["102", "103", "104"]})

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic_a, topic_b),
            search_page_size=2,
        )

        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["counts"]["unique_pmids"], 4)
        self.assertEqual(manifest["counts"]["records_fetched"], 4)
        self.assertEqual(client.efetch_calls, [["101", "102"], ["103", "104"]])

        page_calls = [
            (retstart, retmax)
            for _, retmax, retstart in client.esearch_calls
            if retmax > 0
        ]
        self.assertEqual(page_calls, [(0, 2), (2, 1), (0, 2), (2, 1)])

        run_dir = self.output_root / "runs" / manifest["run_id"]
        rows = [
            json.loads(line)
            for line in (run_dir / "pmid_topics.jsonl").read_text(
                encoding="utf-8"
            ).splitlines()
        ]
        self.assertEqual(
            rows,
            [
                {"pmid": "101", "topic_keys": ["a"]},
                {"pmid": "102", "topic_keys": ["a", "b"]},
                {"pmid": "103", "topic_keys": ["a", "b"]},
                {"pmid": "104", "topic_keys": ["b"]},
            ],
        )

        batches = manifest["batches"]
        self.assertEqual(len(batches), 2)
        for batch, raw_xml in zip(batches, client.efetch_responses):
            batch_file = run_dir / batch["file"]
            self.assertEqual(batch_file.read_bytes(), raw_xml)
            self.assertEqual(batch["sha256"], hashlib.sha256(raw_xml).hexdigest())

        before_search_calls = len(client.esearch_calls)
        before_fetch_calls = len(client.efetch_calls)
        resumed = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic_a, topic_b),
            search_page_size=2,
        )
        self.assertEqual(resumed["run_id"], manifest["run_id"])
        self.assertEqual(len(client.esearch_calls), before_search_calls)
        self.assertEqual(len(client.efetch_calls), before_fetch_calls)

    def test_over_limit_search_is_split_into_entry_date_windows(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        ids = ["201", "202", "203", "204", "205", "206"]
        dates = {
            pmid: date(2020 + index, 1, 1)
            for index, pmid in enumerate(ids)
        }
        client = FakeClient(
            {"query-a": ids},
            batch_size=2,
            entry_dates=dates,
        )

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
            max_uids_per_window=2,
        )

        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["counts"]["unique_pmids"], 6)
        self.assertTrue(any("[EDAT]" in query for query, _, _ in client.esearch_calls))
        windows = manifest["topics"]["a"]["windows"]
        self.assertEqual(windows[0]["reported_count"], 6)
        self.assertEqual(windows[0]["status"], "completed")

    def test_partial_fetch_is_recorded_and_resume_fetches_only_missing_pmids(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["301", "302", "303"]},
            batch_size=2,
            fail_calls={1},
        )

        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["counts"]["unique_pmids"], 3)
        self.assertEqual(first["counts"]["records_fetched"], 1)
        self.assertEqual(first["batches"][0]["status"], "failed")

        first_run_dir = self.output_root / "runs" / first["run_id"]
        preserved_file = first_run_dir / first["batches"][1]["file"]
        preserved_bytes = preserved_file.read_bytes()
        saved_esearch_count = len(client.esearch_calls)

        second = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )

        self.assertEqual(second["status"], "completed")
        self.assertEqual(second["counts"]["records_fetched"], 3)
        self.assertEqual(len(client.esearch_calls), saved_esearch_count)
        self.assertEqual(client.efetch_calls[-1], ["301", "302"])
        self.assertEqual(preserved_file.read_bytes(), preserved_bytes)
        self.assertTrue(second["batches"][0]["resolved"])

    def test_corrupt_batch_is_not_overwritten_and_is_refetched(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient({"query-a": ["351"]}, batch_size=1)
        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )
        run_dir = self.output_root / "runs" / first["run_id"]
        original_file = run_dir / first["batches"][0]["file"]
        original_file.write_bytes(b"corrupted XML")

        resumed = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )

        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(original_file.read_bytes(), b"corrupted XML")
        self.assertEqual(resumed["batches"][0]["status"], "failed")
        self.assertTrue(resumed["batches"][0]["resolved"])
        self.assertEqual(resumed["batches"][1]["status"], "completed")

    def test_interrupted_search_restarts_safely_and_completes_on_resume(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["801", "802", "803"]},
            batch_size=2,
            fail_search_calls={3},
        )

        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["topics"]["a"]["status"], "partial")

        resumed = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )

        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["counts"]["unique_pmids"], 3)
        self.assertEqual(
            [
                retstart
                for _, retmax, retstart in client.esearch_calls
                if retmax > 0
            ],
            [0, 2, 0, 2],
        )
        self.assertEqual(client.efetch_calls[-1], ["803"])

    def test_repeated_pmid_within_search_window_cannot_complete(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["901", "902", "903", "904"]},
            page_overrides={3: ["902", "904"]},
        )

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )

        self.assertEqual(manifest["status"], "partial")
        self.assertEqual(manifest["topics"]["a"]["status"], "partial")
        self.assertEqual(manifest["topics"]["a"]["retrieved_unique_pmids"], 3)
        self.assertEqual(manifest["counts"]["unique_pmids"], 3)

    def test_changed_search_count_cannot_complete_window(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["951", "952", "953"]},
            count_mismatch_calls={3},
        )

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )

        self.assertEqual(manifest["status"], "partial")
        self.assertEqual(manifest["topics"]["a"]["status"], "partial")
        self.assertEqual(manifest["topics"]["a"]["retrieved_unique_pmids"], 2)

    def test_missing_fetch_record_is_refetched_without_replacing_raw_batch(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["1001", "1002"]},
            batch_size=2,
            omit_fetch_calls={1},
            omitted_pmids={"1002"},
        )

        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["counts"]["records_fetched"], 1)
        run_dir = self.output_root / "runs" / first["run_id"]
        first_batch = first["batches"][0]
        original_file = run_dir / first_batch["file"]
        original_bytes = original_file.read_bytes()

        resumed = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )

        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["counts"]["records_fetched"], 2)
        self.assertEqual(original_file.read_bytes(), original_bytes)
        self.assertEqual(resumed["batches"][0]["status"], "partial")
        self.assertTrue(resumed["batches"][0]["resolved"])
        self.assertEqual(resumed["batches"][1]["requested_pmids"], ["1002"])

    def test_malformed_fetch_response_is_not_saved_and_is_retried_on_resume(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["1101"]},
            batch_size=1,
            malformed_fetch_calls={1},
        )

        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )
        self.assertEqual(first["status"], "partial")
        run_dir = self.output_root / "runs" / first["run_id"]
        self.assertFalse((run_dir / first["batches"][0]["file"]).exists())

        resumed = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )

        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["counts"]["records_fetched"], 1)
        self.assertEqual(resumed["batches"][1]["status"], "completed")

    def test_short_page_does_not_mark_search_complete(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = ShortPageClient(
            {"query-a": ["401", "402", "403", "404", "405"]}
        )

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            search_page_size=2,
        )

        self.assertEqual(manifest["status"], "partial")
        self.assertEqual(manifest["topics"]["a"]["status"], "partial")
        self.assertEqual(manifest["counts"]["unique_pmids"], 2)

    def test_empty_search_completes_without_fetch(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient({"query-a": []})

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )

        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["counts"]["unique_pmids"], 0)
        self.assertEqual(client.efetch_calls, [])

    def test_missing_publication_date_is_counted_not_filtered(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient(
            {"query-a": ["501", "502"]},
            missing_publication_dates={"502"},
        )

        manifest = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )

        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(
            manifest["counts"]["records_without_publication_dates"],
            1,
        )
        self.assertEqual(manifest["counts"]["records_fetched"], 2)

    def test_configuration_fingerprint_prevents_unsafe_resume(self):
        first_topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient({"query-a": ["601"], "query-b": ["602"]})
        acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(first_topic,),
        )

        with self.assertRaises(AcquisitionError):
            acquire_pubmed(
                client,
                output_root=self.output_root,
                topics=(PubMedTopic("b", "Topic B", "query-b"),),
            )

    def test_new_run_creates_separate_snapshot(self):
        topic = PubMedTopic("a", "Topic A", "query-a")
        client = FakeClient({"query-a": ["701"]})
        first = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
        )
        second = acquire_pubmed(
            client,
            output_root=self.output_root,
            topics=(topic,),
            new_run=True,
        )

        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(len(list((self.output_root / "runs").iterdir())), 2)


if __name__ == "__main__":
    unittest.main()
