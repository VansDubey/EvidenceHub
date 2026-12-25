# EvidenceHub front-end API contract

This document mirrors the JSDoc definitions and endpoint inventory in
[`src/api/contract.js`](../src/api/contract.js). Paths are relative to
`VITE_API_BASE_URL`. The current front end uses MSW fixtures only; these
contracts describe the shape required when a backend is connected later.

## Shared types

```text
UserRole = "user" | "approver"
DossierStatus = "draft" | "pending_approval" | "approved" | "rejected"
AuthToken = { access_token: string, token_type: "bearer" }
CurrentUser = { id: string, name: string, email: string, role: UserRole }
Topic = {
  id: number,
  gene_name: string,
  disease_name: string,
  description: string | null,
  article_count: number
}
TopicPage = { items: Topic[], page: number, page_size: number, total: number }
TrendPoint = { year: number | null, count: number, topic_id: number }
TopicTrends = {
  items: TrendPoint[],
  unknown_year_count: number,
  unknown_year_by_topic: { topic_id: number, count: number }[],
  is_synthetic: boolean
}
MeshFrequency = { topic_id: number, term: string, count: number }
MeshFrequencyResponse = { items: MeshFrequency[], is_synthetic: boolean }
Article = {
  id: string,
  pmid: string,
  title: string,
  journal: string | null,
  publication_date: string | null,
  publication_year: number | null,
  publication_type: string[],
  authors: string[],
  abstract: string | null,
  abstract_sections: { label: string, text: string }[],
  mesh_terms: string[],
  doi: string | null,
  topic_ids: number[],
  has_abstract: boolean,
  in_chat_corpus: boolean,
  date_precision: "day" | "month" | "year" | "unknown"
}
ArticlePage = {
  items: Article[],
  page: number,
  page_size: number,
  total: number | null,
  has_next: boolean,
  has_previous: boolean
}
QualityCheck = {
  name: string,
  checked: string,
  passed: string,
  failed: string,
  last_run: string,
  status: "pass" | "fail" | "placeholder"
}
Citation = {
  pmid: string,
  title: string,
  journal: string | null,
  year: number | null,
  topic_id: number | null
}
AgentStep = {
  number: number,
  tool: string,
  input: string,
  output: string,
  status: "complete" | "failed"
}
ChatMessage = {
  id: string,
  role: "user" | "assistant",
  text: string,
  question: string,
  topic_id: number | null,
  citations: Citation[],
  steps: AgentStep[],
  not_found: boolean
}
Dossier = {
  id: string,
  topic_id: number,
  title: string,
  summary: string,
  status: DossierStatus,
  supporting: { note: string, pmids: string[] }[],
  contradicting: { note: string, pmids: string[] }[],
  created_by: string,
  updated_at: string,
  agent_trace?: AgentStep[]
}
AuditEntry = {
  id: string,
  dossier_id: string,
  user: string,
  action: string,
  comment: string | null,
  created_at: string
}
DossierDraftRequest = {
  title: string,
  summary: string,
  topic_id: number,
  supporting: { note: string, pmids: string[] }[],
  contradicting: { note: string, pmids: string[] }[]
}
DossierReviewRequest = { comment?: string }
DossierRejectRequest = { comment: string }
PipelineRun = {
  id: string,
  status: "complete" | "running" | "failed" | "placeholder",
  started_at: string,
  finished_at: string | null
}
HealthResponse = { status: "healthy" | "unavailable" }
ApiError = { detail: string | { status: string } }
```

## Endpoints

| Method | Path | Request | Response |
|---|---|---|---|
| POST | `/auth/token` | OAuth2 form fields `username`, `password` | `AuthToken` |
| GET | `/me` | Bearer token | `CurrentUser` |
| GET | `/topics` | Optional `page`, `page_size` | `TopicPage` |
| GET | `/topics/{id}/trends` | Topic ID | `TopicTrends` |
| GET | `/topics/{id}/mesh` | Topic ID | `MeshFrequencyResponse` |
| GET | `/articles` | Optional `q`, `topic`, `year_from`, `year_to`, `publication_type`, `has_abstract`, `in_chat_corpus`, `sort_by`, `sort_order`, `page`, and `page_size` | `ArticlePage` |
| GET | `/articles/{pmid}` | PMID | `Article` |
| GET | `/quality` | None | `{ items: QualityCheck[] }` |
| POST | `/chat` | `{ question: string, topic_id: number \| null }` | `ChatMessage` |
| GET | `/dossiers` | None | `{ items: Dossier[] }` |
| POST | `/dossiers/draft` | `DossierDraftRequest` | `Dossier` |
| GET | `/dossiers/{id}` | Dossier ID | `Dossier` |
| PATCH | `/dossiers/{id}` | Editable dossier fields | `Dossier` |
| POST | `/dossiers/{id}/approve` | Optional `DossierReviewRequest` | Updated `Dossier` |
| POST | `/dossiers/{id}/reject` | `DossierRejectRequest` | Updated `Dossier` |
| GET | `/dossiers/{id}/audit` | Dossier ID | `{ items: AuditEntry[] }` |
| GET | `/runs/{id}` | Run ID | `PipelineRun` |
| GET | `/health` | None | `HealthResponse` |

## Synthetic trend fixture

The MSW trend response contains `is_synthetic: true` and an unknown-year total
plus per-topic unknown-year counts. The yearly series is demonstration data,
not observed PubMed data. A consuming UI must display the label **Synthetic
data** whenever this flag is true. It must not change the supplied dashboard
KPI or topic association figures.

The MeSH mock response also includes `is_synthetic: true` and three generic
terms per topic (`MeSH term A`, `MeSH term B`, and `MeSH term C`). Their counts
are illustrative. The MeSH chart must display **Synthetic data** whenever the
response flag is true.

## Authentication and authorization

The F1 mock login accepts the fixture usernames `user` and `approver`. The
token is held in application memory. Client role gates only control visibility;
the future backend must still enforce authentication and approver authorization
on every protected endpoint.
