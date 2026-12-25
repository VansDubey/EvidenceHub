import { http, HttpResponse } from "msw";
import { articles, auditEntries, dossiers, meshFrequencies, pipelineRun, qualityChecks, syntheticTrendSeries, topics } from "./fixtures.js";

const topicPath = /\/topics$/;
const topicTrendsPath = /\/topics\/([^/]+)\/trends$/;
const topicMeshPath = /\/topics\/([^/]+)\/mesh$/;
const articleDetailPath = /\/articles\/([^/]+)$/;
const dossierDetailPath = /\/dossiers\/([^/]+)$/;
const dossierAuditPath = /\/dossiers\/([^/]+)\/audit$/;
const approvePath = /\/dossiers\/([^/]+)\/approve$/;
const rejectPath = /\/dossiers\/([^/]+)\/reject$/;
const runPath = /\/runs\/([^/]+)$/;

export const handlers = [
  http.post(/\/auth\/token$/, async ({ request }) => {
    const contentType = request.headers.get("content-type") ?? "";
    const body = contentType.includes("application/x-www-form-urlencoded")
      ? Object.fromEntries(await request.formData())
      : await request.json();
    const role = body?.username === "approver" ? "approver" : "user";
    return HttpResponse.json({ access_token: `mock-${role}-token`, token_type: "bearer" });
  }),
  http.get(/\/me$/, ({ request }) => {
    const isApprover = request.headers.get("authorization") === "Bearer mock-approver-token";
    return HttpResponse.json({
      id: isApprover ? "approver-[id]" : "user-[id]",
      name: isApprover ? "[Approver]" : "[User]",
      email: "[Email]",
      role: isApprover ? "approver" : "user",
    });
  }),
  http.get(topicPath, () => HttpResponse.json({ items: topics, page: 1, page_size: topics.length, total: topics.length })),
  http.get(topicTrendsPath, ({ request }) => {
    const topicId = Number(new URL(request.url).pathname.match(/\/topics\/(\d+)\/trends$/)?.[1]);
    return HttpResponse.json({
      ...syntheticTrendSeries,
      items: syntheticTrendSeries.items.filter((item) => item.topic_id === topicId),
      unknown_year_by_topic: syntheticTrendSeries.unknown_year_by_topic.filter((item) => item.topic_id === topicId),
      unknown_year_count: syntheticTrendSeries.unknown_year_by_topic.find((item) => item.topic_id === topicId)?.count ?? 0,
    });
  }),
  http.get(topicMeshPath, ({ request }) => {
    const topicId = Number(new URL(request.url).pathname.match(/\/topics\/(\d+)\/mesh$/)?.[1]);
    return HttpResponse.json({
      ...meshFrequencies,
      items: meshFrequencies.items.filter((item) => item.topic_id === topicId),
    });
  }),
  http.get(/\/articles$/, ({ request }) => {
    const url = new URL(request.url);
    const params = url.searchParams;
    const query = params.get("q")?.trim().toLowerCase();
    const topic = params.get("topic");
    const yearFrom = params.get("year_from");
    const yearTo = params.get("year_to");
    const publicationType = params.get("publication_type");
    const hasAbstract = params.get("has_abstract");
    const inChatCorpus = params.get("in_chat_corpus");
    const sortBy = params.get("sort_by") ?? "publication_year";
    const sortOrder = params.get("sort_order") === "asc" ? "asc" : "desc";
    const page = Math.max(1, Number(params.get("page") ?? 1));
    const pageSize = Math.max(1, Number(params.get("page_size") ?? 20));

    let filtered = articles.filter((article) => {
      if (query && ![article.title, article.pmid, article.journal ?? "", article.abstract ?? ""]
        .some((field) => field.toLowerCase().includes(query))) return false;
      if (topic && !article.topic_ids.includes(Number(topic))) return false;
      if (yearFrom && (article.publication_year == null || article.publication_year < Number(yearFrom))) return false;
      if (yearTo && (article.publication_year == null || article.publication_year > Number(yearTo))) return false;
      if (publicationType && !article.publication_type.includes(publicationType)) return false;
      if (hasAbstract && String(article.has_abstract) !== hasAbstract) return false;
      if (inChatCorpus && String(article.in_chat_corpus) !== inChatCorpus) return false;
      return true;
    });

    const sortField = sortBy === "title" || sortBy === "journal" ? sortBy : "publication_year";
    filtered = [...filtered].sort((left, right) => {
      const leftValue = left[sortField] ?? "";
      const rightValue = right[sortField] ?? "";
      const comparison = String(leftValue).localeCompare(String(rightValue), undefined, { numeric: true });
      return sortOrder === "asc" ? comparison : -comparison;
    });

    // The one placeholder record is repeated for page two only to exercise pagination controls.
    const items = filtered.length ? [filtered[0]] : [];
    return HttpResponse.json({
      items,
      page,
      page_size: pageSize,
      total: null,
      has_next: page < 2 && filtered.length > 0,
      has_previous: page > 1,
    });
  }),
  http.get(articleDetailPath, () => HttpResponse.json(articles[0])),
  http.get(/\/quality$/, () => HttpResponse.json({ items: qualityChecks })),
  http.post(/\/chat$/, async ({ request }) => {
    const body = await request.json();
    const citationArticle = articles[0];
    return HttpResponse.json({
      id: "message-[id]",
      role: "assistant",
      text: "[Assistant answer]",
      question: body?.question ?? "[Question]",
      topic_id: body?.topic_id ?? null,
      citations: [{
        pmid: citationArticle.pmid,
        title: citationArticle.title,
        journal: citationArticle.journal,
        year: citationArticle.publication_year,
        topic_id: citationArticle.topic_ids[0] ?? null,
      }],
      steps: [{
        number: 1,
        tool: "[Retrieval tool]",
        input: "[Search input]",
        output: "[Retrieved source placeholder]",
        status: "complete",
      }],
      not_found: false,
    });
  }),
  http.get(/\/dossiers$/, () => HttpResponse.json({ items: dossiers })),
  http.post(/\/dossiers\/draft$/, async ({ request }) => {
    const body = await request.json();
    return HttpResponse.json({ ...dossiers[0], ...body, status: "draft" }, { status: 201 });
  }),
  http.get(dossierDetailPath, ({ params }) => {
    const dossier = dossiers.find((item) => item.id === decodeURIComponent(String(params[0])));
    return dossier
      ? HttpResponse.json(dossier)
      : HttpResponse.json({ detail: "Dossier not found" }, { status: 404 });
  }),
  http.patch(dossierDetailPath, async ({ params, request }) => {
    const dossier = dossiers.find((item) => item.id === decodeURIComponent(String(params[0])));
    if (!dossier) return HttpResponse.json({ detail: "Dossier not found" }, { status: 404 });
    const updates = await request.json();
    return HttpResponse.json({ ...dossier, ...updates, id: dossier.id, status: dossier.status });
  }),
  http.post(approvePath, ({ params }) => {
    const dossier = dossiers.find((item) => item.id === decodeURIComponent(String(params[0])));
    return dossier
      ? HttpResponse.json({ ...dossier, status: "approved" })
      : HttpResponse.json({ detail: "Dossier not found" }, { status: 404 });
  }),
  http.post(rejectPath, async ({ params, request }) => {
    const dossier = dossiers.find((item) => item.id === decodeURIComponent(String(params[0])));
    if (!dossier) return HttpResponse.json({ detail: "Dossier not found" }, { status: 404 });
    const body = await request.json();
    return HttpResponse.json({ ...dossier, status: "rejected", review_comment: body?.comment ?? "[Comment]" });
  }),
  http.get(dossierAuditPath, ({ params }) => HttpResponse.json({
    items: auditEntries.filter((entry) => entry.dossier_id === decodeURIComponent(String(params[0]))),
  })),
  http.get(runPath, () => HttpResponse.json(pipelineRun)),
  http.get(/\/health$/, () => HttpResponse.json({ status: "healthy" })),
];
