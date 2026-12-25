from __future__ import annotations

import json
import logging
import unittest
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_jwt_algorithm, get_jwt_secret_key
from app.core.security import PASSWORD_HASHER, create_access_token
from app.database import engine, get_db
from app.main import app
from app.models import AgentRun, Article, User


EXPECTED_OPENAPI_PATHS = {
    "/",
    "/health",
    "/api/v1/health",
    "/api/v1/database/health",
    "/api/v1/database/session-health",
    "/api/v1/auth/token",
    "/api/v1/auth/login",
    "/api/v1/me",
    "/api/v1/auth/me",
    "/api/v1/topics",
    "/api/v1/topics/{topic_id}",
    "/api/v1/topics/{topic_id}/trends",
    "/api/v1/topics/{topic_id}/mesh",
    "/api/v1/articles",
    "/api/v1/articles/{pmid}",
    "/api/v1/quality",
    "/api/v1/quality-checks",
    "/api/v1/dossiers",
    "/api/v1/dossiers/draft",
    "/api/v1/dossiers/{dossier_id}",
    "/api/v1/dossiers/{dossier_id}/approve",
    "/api/v1/dossiers/{dossier_id}/reject",
    "/api/v1/dossiers/{dossier_id}/audit",
}


class _ListLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


class Day3ApiTests(unittest.TestCase):
    """Isolated API/auth/RBAC tests wrapped in a rolled-back outer PostgreSQL transaction."""

    def setUp(self) -> None:
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

        # Create ephemeral users inside the rolled-back outer transaction.
        self.user_pw = "TestUserPass!123"
        self.other_pw = "OtherUserPass!123"
        self.approver_pw = "TestApproverPass!123"

        self.user = User(
            name="Ephemeral Researcher",
            email="ephemeral.researcher@example.test",
            password_hash=PASSWORD_HASHER.hash(self.user_pw),
            role="user",
            is_active=True,
        )
        self.other_user = User(
            name="Second Researcher",
            email="second.researcher@example.test",
            password_hash=PASSWORD_HASHER.hash(self.other_pw),
            role="user",
            is_active=True,
        )
        self.approver = User(
            name="Ephemeral Approver",
            email="ephemeral.approver@example.test",
            password_hash=PASSWORD_HASHER.hash(self.approver_pw),
            role="approver",
            is_active=True,
        )
        self.db.add_all([self.user, self.other_user, self.approver])
        self.db.flush()

        def _override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = _override_get_db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def _auth_header(self, user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(user)}"}

    def _sample_real_pmid(self) -> str:
        pmid = self.db.scalar(select(Article.pmid).limit(1))
        self.assertIsNotNone(pmid, "Expected real PubMed articles loaded in PostgreSQL")
        return str(pmid)

    def test_auth_login_me_and_invalid_tokens(self) -> None:
        # Real Argon2id login via /auth/token
        token_resp = self.client.post(
            "/api/v1/auth/token",
            data={"username": self.user.email, "password": self.user_pw},
        )
        self.assertEqual(token_resp.status_code, 200)
        body = token_resp.json()
        self.assertEqual(body["token_type"], "bearer")
        self.assertTrue(body["access_token"])

        # Real login via alias /auth/login
        login_resp = self.client.post(
            "/api/v1/auth/login",
            data={"username": self.approver.email, "password": self.approver_pw},
        )
        self.assertEqual(login_resp.status_code, 200)
        approver_token = login_resp.json()["access_token"]

        # Wrong password -> 401
        bad_pw = self.client.post(
            "/api/v1/auth/token",
            data={"username": self.user.email, "password": "wrong-password"},
        )
        self.assertEqual(bad_pw.status_code, 401)
        self.assertEqual(bad_pw.json()["error_code"], "http_401")

        # GET /me & /auth/me
        me_resp = self.client.get(
            "/api/v1/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.json()["role"], "user")
        self.assertEqual(me_resp.json()["id"], str(self.user.id))

        auth_me_resp = self.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {approver_token}"},
        )
        self.assertEqual(auth_me_resp.status_code, 200)
        self.assertEqual(auth_me_resp.json()["role"], "approver")

        # Missing token -> 401
        self.assertEqual(self.client.get("/api/v1/me").status_code, 401)

        # Malformed token -> 401
        self.assertEqual(
            self.client.get(
                "/api/v1/me",
                headers={"Authorization": "Bearer not-a-valid-jwt"},
            ).status_code,
            401,
        )

        # Expired token -> 401
        expired_token = jwt.encode(
            {
                "sub": str(self.user.id),
                "role": "user",
                "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
            },
            get_jwt_secret_key(),
            algorithm=get_jwt_algorithm(),
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/me",
                headers={"Authorization": f"Bearer {expired_token}"},
            ).status_code,
            401,
        )

    def test_topics_trends_mesh_articles_and_quality_read_endpoints(self) -> None:
        headers = self._auth_header(self.user)

        # Topics
        topics_r = self.client.get("/api/v1/topics", headers=headers)
        self.assertEqual(topics_r.status_code, 200)
        self.assertEqual(topics_r.json()["total"], 5)

        # Trends: brca1 2020-2024 sum = 4,002; unknown_year_count = 23; is_synthetic = False
        brca1_r = self.client.get(
            "/api/v1/topics/brca1/trends?year_from=2020&year_to=2024",
            headers=headers,
        )
        self.assertEqual(brca1_r.status_code, 200)
        brca1_body = brca1_r.json()
        self.assertFalse(brca1_body["is_synthetic"])
        self.assertEqual(sum(p["count"] for p in brca1_body["items"]), 4002)
        self.assertEqual(brca1_body["unknown_year_count"], 23)

        # MeSH top 5
        mesh_r = self.client.get("/api/v1/topics/brca1/mesh?limit=5", headers=headers)
        self.assertEqual(mesh_r.status_code, 200)
        self.assertFalse(mesh_r.json()["is_synthetic"])
        self.assertEqual(len(mesh_r.json()["items"]), 5)

        # Articles multi-filter & pagination
        sample_r = self.client.get(
            "/api/v1/articles?in_embedding_sample=true&page=1&page_size=5",
            headers=headers,
        )
        self.assertEqual(sample_r.status_code, 200)
        self.assertEqual(sample_r.json()["total"], 8000)
        self.assertTrue(sample_r.json()["has_next"])
        self.assertFalse(sample_r.json()["has_previous"])

        filtered_r = self.client.get(
            "/api/v1/articles?topic=egfr&year=2023&publication_type=Journal%20Article&q=EGFR&page=2&page_size=5",
            headers=headers,
        )
        self.assertEqual(filtered_r.status_code, 200)
        self.assertGreater(filtered_r.json()["total"], 0)
        self.assertTrue(filtered_r.json()["has_previous"])

        # Article detail 200 / 404
        pmid = self._sample_real_pmid()
        detail_r = self.client.get(f"/api/v1/articles/{pmid}", headers=headers)
        self.assertEqual(detail_r.status_code, 200)
        self.assertEqual(detail_r.json()["pmid"], pmid)

        missing_r = self.client.get("/api/v1/articles/0000000000", headers=headers)
        self.assertEqual(missing_r.status_code, 404)
        self.assertEqual(missing_r.json()["error_code"], "http_404")

        # Quality checks (both /quality and /quality-checks)
        q1 = self.client.get("/api/v1/quality", headers=headers)
        q2 = self.client.get("/api/v1/quality-checks", headers=headers)
        self.assertEqual(q1.status_code, 200)
        self.assertEqual(q2.status_code, 200)
        self.assertEqual(len(q1.json()["items"]), 7)
        self.assertEqual(len(q2.json()["items"]), 7)

    def test_dossier_lifecycle_rbac_and_audit_log(self) -> None:
        user_headers = self._auth_header(self.user)
        other_headers = self._auth_header(self.other_user)
        approver_headers = self._auth_header(self.approver)
        real_pmid = self._sample_real_pmid()

        # Unauthenticated calls -> 401
        self.assertEqual(
            self.client.post("/api/v1/dossiers/draft", json={"title": "x", "topic_id": 1}).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/v1/dossiers").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/dossiers/1").status_code, 401)
        self.assertEqual(
            self.client.patch("/api/v1/dossiers/1", json={"title": "y"}).status_code,
            401,
        )
        self.assertEqual(self.client.post("/api/v1/dossiers/1/approve").status_code, 401)
        self.assertEqual(
            self.client.post("/api/v1/dossiers/1/reject", json={"comment": "no"}).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/v1/dossiers/1/audit").status_code, 401)

        # Unknown PMID rejected with 400
        bad_pmid_r = self.client.post(
            "/api/v1/dossiers/draft",
            headers=user_headers,
            json={
                "title": "Bad PMID draft",
                "summary": "Summary",
                "topic_id": 1,
                "supporting": [{"note": "claim", "pmids": ["999999999999"]}],
                "contradicting": [],
            },
        )
        self.assertEqual(bad_pmid_r.status_code, 400)

        # Seed an ephemeral AgentRun for BRCA1 inside the rolled-back transaction
        self.db.add(
            AgentRun(
                run_id="ephemeral-agent-run-1",
                user_id=self.user.id,
                topic="brca1",
                status="completed",
                tool_calls_json=[
                    {
                        "number": 1,
                        "tool": "get_trends",
                        "input": "brca1",
                        "output": "16526 articles",
                        "status": "complete",
                    }
                ],
                final_recommendation="Draft compiled",
                step_count=1,
            )
        )
        self.db.flush()

        # Create valid draft -> 201 + citation + initial audit_log
        draft_r = self.client.post(
            "/api/v1/dossiers/draft",
            headers=user_headers,
            json={
                "title": "BRCA1 Evidence Dossier",
                "summary": "Initial synthesis",
                "topic_id": 1,
                "supporting": [{"note": "Strong association", "pmids": [real_pmid]}],
                "contradicting": [],
            },
        )
        self.assertEqual(draft_r.status_code, 201)
        draft = draft_r.json()
        dossier_id = draft["id"]
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["supporting"][0]["pmids"], [real_pmid])
        self.assertEqual(len(draft["audit_log"]), 1)
        self.assertEqual(draft["audit_log"][0]["action"], "created")
        self.assertEqual(len(draft["agent_trace"]), 1)

        # List & detail
        list_r = self.client.get("/api/v1/dossiers", headers=user_headers)
        self.assertEqual(list_r.status_code, 200)
        self.assertGreaterEqual(list_r.json()["total"], 1)

        detail_r = self.client.get(f"/api/v1/dossiers/{dossier_id}", headers=user_headers)
        self.assertEqual(detail_r.status_code, 200)
        self.assertEqual(detail_r.json()["id"], dossier_id)

        # PATCH by different non-approver user -> 403
        forbidden_patch = self.client.patch(
            f"/api/v1/dossiers/{dossier_id}",
            headers=other_headers,
            json={"title": "Hijack"},
        )
        self.assertEqual(forbidden_patch.status_code, 403)

        # PATCH by creator -> 200 + audit row
        ok_patch = self.client.patch(
            f"/api/v1/dossiers/{dossier_id}",
            headers=user_headers,
            json={"title": "BRCA1 Updated Dossier", "status": "pending_approval"},
        )
        self.assertEqual(ok_patch.status_code, 200)
        self.assertEqual(ok_patch.json()["status"], "pending_approval")
        self.assertEqual(len(ok_patch.json()["audit_log"]), 2)

        # Approve by standard user -> 403 (AC-11)
        user_approve = self.client.post(
            f"/api/v1/dossiers/{dossier_id}/approve",
            headers=user_headers,
        )
        self.assertEqual(user_approve.status_code, 403)
        self.assertEqual(user_approve.json()["error_code"], "http_403")

        # Approve by approver -> 200 + status approved + audit row
        approver_ok = self.client.post(
            f"/api/v1/dossiers/{dossier_id}/approve",
            headers=approver_headers,
            json={"comment": "Verified citations"},
        )
        self.assertEqual(approver_ok.status_code, 200)
        self.assertEqual(approver_ok.json()["status"], "approved")
        self.assertIsNotNone(approver_ok.json()["reviewed_at"])

        # Repeat approve or PATCH after approval -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/dossiers/{dossier_id}/approve",
                headers=approver_headers,
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/v1/dossiers/{dossier_id}",
                headers=approver_headers,
                json={"title": "After approve"},
            ).status_code,
            409,
        )

        # Audit log chronological order: created -> updated -> approved
        audit_r = self.client.get(f"/api/v1/dossiers/{dossier_id}/audit", headers=user_headers)
        self.assertEqual(audit_r.status_code, 200)
        actions = [entry["action"] for entry in audit_r.json()["items"]]
        self.assertEqual(actions, ["created", "updated", "approved"])
        self.assertEqual(audit_r.json()["items"][-1]["comment"], "Verified citations")

        # Reject flow on a fresh draft
        draft2_r = self.client.post(
            "/api/v1/dossiers/draft",
            headers=user_headers,
            json={"title": "Second Draft", "summary": "Needs work", "topic_id": 1},
        )
        self.assertEqual(draft2_r.status_code, 201)
        d2_id = draft2_r.json()["id"]

        # Reject by standard user -> 403 (AC-11)
        self.assertEqual(
            self.client.post(
                f"/api/v1/dossiers/{d2_id}/reject",
                headers=user_headers,
                json={"comment": "Cannot reject"},
            ).status_code,
            403,
        )

        # Reject by approver -> 200 + audit row
        reject_ok = self.client.post(
            f"/api/v1/dossiers/{d2_id}/reject",
            headers=approver_headers,
            json={"comment": "Missing contradicting studies"},
        )
        self.assertEqual(reject_ok.status_code, 200)
        self.assertEqual(reject_ok.json()["status"], "rejected")

        # Repeat reject -> 409
        self.assertEqual(
            self.client.post(
                f"/api/v1/dossiers/{d2_id}/reject",
                headers=approver_headers,
                json={"comment": "Again"},
            ).status_code,
            409,
        )

    def test_observability_error_envelope_logs_and_openapi_docs(self) -> None:
        headers = self._auth_header(self.user)
        custom_rid = "req-day3-trace-001"

        # 422 validation error envelope + echoed X-Request-ID
        r422 = self.client.post(
            "/api/v1/dossiers/draft",
            headers={**headers, "X-Request-ID": custom_rid},
            json={"title": "", "topic_id": 0},
        )
        self.assertEqual(r422.status_code, 422)
        self.assertEqual(r422.headers.get("X-Request-ID"), custom_rid)
        body422 = r422.json()
        self.assertEqual(body422["error_code"], "validation_error")
        self.assertEqual(body422["request_id"], custom_rid)
        self.assertIn("detail", body422)

        # Structured JSON log capture
        logger = logging.getLogger("evidencehub")
        handler = _ListLogHandler()
        handler.setFormatter(logger.handlers[0].formatter)
        logger.addHandler(handler)
        try:
            health_r = self.client.get("/health", headers={"X-Request-ID": "req-log-check"})
            self.assertEqual(health_r.status_code, 200)
            self.assertEqual(health_r.headers.get("X-Request-ID"), "req-log-check")
        finally:
            logger.removeHandler(handler)

        self.assertTrue(handler.messages)
        parsed_log = json.loads(handler.messages[-1])
        self.assertEqual(parsed_log["request_id"], "req-log-check")
        self.assertEqual(parsed_log["method"], "GET")
        self.assertEqual(parsed_log["path"], "/health")
        self.assertEqual(parsed_log["status"], 200)
        self.assertIsInstance(parsed_log["duration_ms"], (int, float))

        # AC-10: Swagger /docs and /openapi.json list all 23 endpoints
        docs_r = self.client.get("/docs")
        self.assertEqual(docs_r.status_code, 200)
        openapi_r = self.client.get("/openapi.json")
        self.assertEqual(openapi_r.status_code, 200)
        paths = set(openapi_r.json()["paths"].keys())
        self.assertEqual(paths, EXPECTED_OPENAPI_PATHS)


if __name__ == "__main__":
    unittest.main()
