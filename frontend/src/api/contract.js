/** @typedef {"user" | "approver"} UserRole */
/** @typedef {"draft" | "pending_approval" | "approved" | "rejected"} DossierStatus */
/** @typedef {{access_token: string, token_type: "bearer"}} AuthToken */
/** @typedef {{id: string, name: string, email: string, role: UserRole}} CurrentUser */
/** @typedef {{id: number, gene_name: string, disease_name: string, description: string|null, article_count: number}} Topic */
/** @typedef {{items: Topic[], page: number, page_size: number, total: number}} TopicPage */
/** @typedef {{year: number|null, count: number, topic_id: number}} TrendPoint */
/** @typedef {{items: TrendPoint[], unknown_year_count: number, unknown_year_by_topic: {topic_id: number, count: number}[], is_synthetic: boolean}} TopicTrends */
/** @typedef {{topic_id: number, term: string, count: number}} MeshFrequency */
/** @typedef {{items: MeshFrequency[], is_synthetic: boolean}} MeshFrequencyResponse */
/** @typedef {{label: string, text: string}} AbstractSection */
/** @typedef {{id: string, pmid: string, title: string, journal: string|null, publication_date: string|null, publication_year: number|null, publication_type: string[], authors: string[], abstract: string|null, abstract_sections: AbstractSection[], mesh_terms: string[], doi: string|null, topic_ids: number[], has_abstract: boolean, in_chat_corpus: boolean, date_precision: "day"|"month"|"year"|"unknown"}} Article */
/** @typedef {{items: Article[], page: number, page_size: number, total: number|null, has_next: boolean, has_previous: boolean}} ArticlePage */
/** @typedef {{name: string, checked: string, passed: string, failed: string, last_run: string, status: "pass"|"fail"|"placeholder"}} QualityCheck */
/** @typedef {{question: string, topic_id: number|null}} ChatRequest */
/** @typedef {{pmid: string, title: string, journal: string|null, year: number|null, topic_id: number|null}} Citation */
/** @typedef {{number: number, tool: string, input: string, output: string, status: "complete"|"failed"}} AgentStep */
/** @typedef {{id: string, role: "user"|"assistant", text: string, question: string, topic_id: number|null, citations: Citation[], steps: AgentStep[], not_found: boolean}} ChatMessage */
/** @typedef {{id: string, topic_id: number, title: string, summary: string, status: DossierStatus, supporting: {note: string, pmids: string[]}[], contradicting: {note: string, pmids: string[]}[], created_by: string, updated_at: string, agent_trace?: AgentStep[]}} Dossier */
/** @typedef {{id: string, dossier_id: string, user: string, action: string, comment: string|null, created_at: string}} AuditEntry */
/** @typedef {{title: string, summary: string, topic_id: number, supporting: {note: string, pmids: string[]}[], contradicting: {note: string, pmids: string[]}[]}} DossierDraftRequest */
/** @typedef {{comment?: string}} DossierReviewRequest */
/** @typedef {{comment: string}} DossierRejectRequest */
/** @typedef {{detail: string|{status: string}}} ApiError */
/** @typedef {{id: string, status: "complete"|"running"|"failed"|"placeholder", started_at: string, finished_at: string|null}} PipelineRun */
/** @typedef {{status: "healthy"|"unavailable"}} HealthResponse */

/** Endpoint inventory relative to VITE_API_BASE_URL. */
export const apiContract = Object.freeze({
  authToken: { method: "POST", path: "/auth/token" },
  currentUser: { method: "GET", path: "/me" },
  topics: { method: "GET", path: "/topics" },
  topicTrends: { method: "GET", path: "/topics/:id/trends" },
  topicMesh: { method: "GET", path: "/topics/:id/mesh" },
  articles: { method: "GET", path: "/articles" },
  articleDetail: { method: "GET", path: "/articles/:pmid" },
  quality: { method: "GET", path: "/quality" },
  chat: { method: "POST", path: "/chat" },
  dossiers: { method: "GET", path: "/dossiers" },
  createDossierDraft: { method: "POST", path: "/dossiers/draft" },
  dossierDetail: { method: "GET", path: "/dossiers/:id" },
  updateDossier: { method: "PATCH", path: "/dossiers/:id" },
  approveDossier: { method: "POST", path: "/dossiers/:id/approve" },
  rejectDossier: { method: "POST", path: "/dossiers/:id/reject" },
  dossierAudit: { method: "GET", path: "/dossiers/:id/audit" },
  pipelineRun: { method: "GET", path: "/runs/:id" },
  health: { method: "GET", path: "/health" },
});
