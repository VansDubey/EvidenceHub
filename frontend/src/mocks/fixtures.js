export const topics = [
  { id: 1, gene_name: "BRCA1", disease_name: "Hereditary breast and ovarian cancer", description: "[Topic description]", article_count: 16526 },
  { id: 2, gene_name: "CFTR", disease_name: "Cystic fibrosis", description: "[Topic description]", article_count: 13411 },
  { id: 3, gene_name: "EGFR", disease_name: "Non-small cell lung cancer", description: "[Topic description]", article_count: 22212 },
  { id: 4, gene_name: "HBB", disease_name: "Sickle cell disease", description: "[Topic description]", article_count: 237 },
  { id: 5, gene_name: "TP53", disease_name: "Li-Fraumeni syndrome", description: "[Topic description]", article_count: 917 },
];

export const articles = [
  {
    id: "article-[id]",
    pmid: "[id]",
    title: "[Article title]",
    journal: "[Journal]",
    publication_date: null,
    publication_year: null,
    publication_type: ["[Publication type]"],
    authors: ["[Author]"],
    abstract: "[Abstract text]",
    abstract_sections: [{ label: "[Abstract section]", text: "[Abstract text]" }],
    mesh_terms: ["[MeSH term]"],
    doi: null,
    topic_ids: [1],
    has_abstract: true,
    in_chat_corpus: true,
    date_precision: "unknown",
  },
];

export const qualityChecks = [
  {
    name: "[Quality check]",
    checked: "[placeholder]",
    passed: "[placeholder]",
    failed: "[placeholder]",
    last_run: "[placeholder]",
    status: "placeholder",
  },
];

export const dossiers = [
  {
    id: "dossier-draft-[id]",
    topic_id: 5,
    title: "[Draft dossier title]",
    summary: "[Draft dossier summary]",
    status: "draft",
    supporting: [{ note: "[Evidence note]", pmids: ["[id]"] }],
    contradicting: [],
    created_by: "[User]",
    updated_at: "[Timestamp]",
  },
  {
    id: "dossier-pending-[id]",
    topic_id: 1,
    title: "[Pending dossier title]",
    summary: "[Pending dossier summary]",
    status: "pending_approval",
    supporting: [{ note: "[Supporting evidence note]", pmids: ["[id]"] }],
    contradicting: [{ note: "[Contradicting evidence note]", pmids: ["[id]"] }],
    created_by: "[User]",
    updated_at: "[Timestamp]",
    agent_trace: [{ number: 1, tool: "[Retrieval step]", input: "[Input]", output: "[Output]", status: "complete" }],
  },
  {
    id: "dossier-approved-[id]",
    topic_id: 2,
    title: "[Approved dossier title]",
    summary: "[Approved dossier summary]",
    status: "approved",
    supporting: [{ note: "[Supporting evidence note]", pmids: ["[id]"] }],
    contradicting: [],
    created_by: "[User]",
    updated_at: "[Timestamp]",
  },
  {
    id: "dossier-rejected-[id]",
    topic_id: 3,
    title: "[Rejected dossier title]",
    summary: "[Rejected dossier summary]",
    status: "rejected",
    supporting: [],
    contradicting: [{ note: "[Contradicting evidence note]", pmids: ["[id]"] }],
    created_by: "[User]",
    updated_at: "[Timestamp]",
  },
];

export const auditEntries = [
  {
    id: "audit-[id]",
    dossier_id: "dossier-pending-[id]",
    user: "[User]",
    action: "[Status change]",
    comment: null,
    created_at: "[Timestamp]",
  },
];

export const pipelineRun = {
  id: "run-[id]",
  status: "placeholder",
  started_at: "[Timestamp]",
  finished_at: null,
};

// Synthetic trend series only demonstrate the chart shape; they are not observed PubMed counts.
export const syntheticTrendSeries = {
  is_synthetic: true,
  unknown_year_count: 296,
  unknown_year_by_topic: [
    { topic_id: 1, count: 90 },
    { topic_id: 2, count: 70 },
    { topic_id: 3, count: 120 },
    { topic_id: 4, count: 4 },
    { topic_id: 5, count: 12 },
  ],
  items: [
    { year: 2021, count: 1120, topic_id: 1 },
    { year: 2022, count: 1260, topic_id: 1 },
    { year: 2023, count: 1440, topic_id: 1 },
    { year: 2024, count: 1590, topic_id: 1 },
    { year: 2025, count: 1710, topic_id: 1 },
    { year: 2021, count: 840, topic_id: 2 },
    { year: 2022, count: 880, topic_id: 2 },
    { year: 2023, count: 930, topic_id: 2 },
    { year: 2024, count: 970, topic_id: 2 },
    { year: 2025, count: 1010, topic_id: 2 },
    { year: 2021, count: 1450, topic_id: 3 },
    { year: 2022, count: 1550, topic_id: 3 },
    { year: 2023, count: 1690, topic_id: 3 },
    { year: 2024, count: 1770, topic_id: 3 },
    { year: 2025, count: 1910, topic_id: 3 },
    { year: 2021, count: 12, topic_id: 4 },
    { year: 2022, count: 14, topic_id: 4 },
    { year: 2023, count: 16, topic_id: 4 },
    { year: 2024, count: 18, topic_id: 4 },
    { year: 2025, count: 20, topic_id: 4 },
    { year: 2021, count: 48, topic_id: 5 },
    { year: 2022, count: 53, topic_id: 5 },
    { year: 2023, count: 59, topic_id: 5 },
    { year: 2024, count: 67, topic_id: 5 },
    { year: 2025, count: 76, topic_id: 5 },
  ],
};

// Synthetic MeSH frequency fixture: generic term labels are illustrative, not observed results.
export const meshFrequencies = {
  is_synthetic: true,
  items: [
    { topic_id: 1, term: "MeSH term A", count: 12 },
    { topic_id: 1, term: "MeSH term B", count: 8 },
    { topic_id: 1, term: "MeSH term C", count: 5 },
    { topic_id: 2, term: "MeSH term A", count: 10 },
    { topic_id: 2, term: "MeSH term B", count: 7 },
    { topic_id: 2, term: "MeSH term C", count: 4 },
    { topic_id: 3, term: "MeSH term A", count: 15 },
    { topic_id: 3, term: "MeSH term B", count: 9 },
    { topic_id: 3, term: "MeSH term C", count: 6 },
    { topic_id: 4, term: "MeSH term A", count: 4 },
    { topic_id: 4, term: "MeSH term B", count: 3 },
    { topic_id: 4, term: "MeSH term C", count: 2 },
    { topic_id: 5, term: "MeSH term A", count: 8 },
    { topic_id: 5, term: "MeSH term B", count: 6 },
    { topic_id: 5, term: "MeSH term C", count: 3 },
  ],
};
