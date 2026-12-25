import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "../../api/client.js";
import { ArticleDetailDrawer } from "../../components/ArticleDetailDrawer.jsx";
import { DataState } from "../../components/DataState.jsx";

const topicColors = {
  BRCA1: "#0F766E",
  CFTR: "#2563EB",
  EGFR: "#D97706",
  HBB: "#9333EA",
  TP53: "#E11D48",
};

const emptyFilters = {
  q: "",
  topic: "",
  year_from: "",
  year_to: "",
  publication_type: "",
  has_abstract: "",
  in_chat_corpus: "",
  sort_by: "publication_year",
  sort_order: "desc",
};

function buildArticlesPath(filters, page) {
  const params = new URLSearchParams({ page: String(page), page_size: "20" });
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== "") params.set(key, value);
  });
  return `/articles?${params.toString()}`;
}

function getViewStatus(articlesQuery, topicsQuery, items) {
  if (articlesQuery.isError || topicsQuery.isError) return "error";
  if (articlesQuery.isLoading || topicsQuery.isLoading) return "loading";
  return items.length ? "success" : "empty";
}

function TopicChips({ article, topics }) {
  const linkedTopics = article.topic_ids
    .map((topicId) => topics.find((topic) => topic.id === topicId))
    .filter(Boolean);

  return (
    <span className="article-topic-chips">
      {linkedTopics.map((topic) => (
        <span
          className="article-topic-chip"
          key={topic.id}
          style={{ "--topic-color": topicColors[topic.gene_name] }}
        >
          {topic.gene_name}
        </span>
      ))}
    </span>
  );
}

function AbstractBadge({ article }) {
  return (
    <span className={`article-abstract-badge${article.has_abstract ? " is-present" : " is-missing"}`}>
      {article.has_abstract ? "Abstract placeholder" : "No abstract"}
    </span>
  );
}

function ArticleTitleButton({ article, onOpen }) {
  return (
    <div className="article-title-cell">
      <button className="article-title-button" onClick={(event) => onOpen(article, event)} type="button">
        {article.title}
      </button>
      <span className="article-pmid mono-id">PMID {article.pmid}</span>
    </div>
  );
}

function ArticleFilters({ filters, topics, onChange, onClear, onClose }) {
  return (
    <form className="article-filter-panel" onSubmit={(event) => event.preventDefault()}>
      <div className="article-filter-sheet-heading">
        <strong>Filters and sorting</strong>
        <button aria-label="Close article filters" className="button button-outline article-filter-close" onClick={onClose} type="button">Close</button>
      </div>
      <label className="article-search-field" htmlFor="article-search">
        <span>Search articles</span>
        <input
          id="article-search"
          onChange={(event) => onChange("q", event.target.value)}
          placeholder="Search title, PMID, journal, or abstract"
          type="search"
          value={filters.q}
        />
      </label>

      <div className="article-filter-grid">
        <label htmlFor="article-topic-filter">
          Topic
          <select id="article-topic-filter" onChange={(event) => onChange("topic", event.target.value)} value={filters.topic}>
            <option value="">All topics</option>
            {topics.map((topic) => <option key={topic.id} value={topic.id}>{topic.gene_name}</option>)}
          </select>
        </label>

        <fieldset className="article-year-range">
          <legend>Publication year range</legend>
          <label htmlFor="article-year-from">From
            <input id="article-year-from" inputMode="numeric" onChange={(event) => onChange("year_from", event.target.value)} placeholder="[year]" type="number" value={filters.year_from} />
          </label>
          <label htmlFor="article-year-to">To
            <input id="article-year-to" inputMode="numeric" onChange={(event) => onChange("year_to", event.target.value)} placeholder="[year]" type="number" value={filters.year_to} />
          </label>
        </fieldset>

        <label htmlFor="article-type-filter">
          Publication type
          <select id="article-type-filter" onChange={(event) => onChange("publication_type", event.target.value)} value={filters.publication_type}>
            <option value="">All publication types</option>
            <option value="[Publication type]">[Publication type]</option>
          </select>
        </label>

        <label htmlFor="abstract-filter">
          Abstract presence
          <select id="abstract-filter" onChange={(event) => onChange("has_abstract", event.target.value)} value={filters.has_abstract}>
            <option value="">All records</option>
            <option value="true">Has abstract</option>
            <option value="false">No abstract</option>
          </select>
        </label>

        <label htmlFor="chat-corpus-filter">
          Chat corpus
          <select id="chat-corpus-filter" onChange={(event) => onChange("in_chat_corpus", event.target.value)} value={filters.in_chat_corpus}>
            <option value="">All records</option>
            <option value="true">In chat corpus</option>
            <option value="false">Not in chat corpus</option>
          </select>
        </label>
      </div>

      <div className="article-sort-row">
        <label htmlFor="article-sort-by">Sort by
          <select id="article-sort-by" onChange={(event) => onChange("sort_by", event.target.value)} value={filters.sort_by}>
            <option value="publication_year">Publication year</option>
            <option value="title">Title</option>
            <option value="journal">Journal</option>
          </select>
        </label>
        <label htmlFor="article-sort-order">Order
          <select id="article-sort-order" onChange={(event) => onChange("sort_order", event.target.value)} value={filters.sort_order}>
            <option value="desc">Descending</option>
            <option value="asc">Ascending</option>
          </select>
        </label>
        <button className="button button-outline clear-filters-button" onClick={onClear} type="button">Clear filters</button>
      </div>
    </form>
  );
}

function ArticleTable({ items, topics, onOpen }) {
  return (
    <div className="article-table-wrap">
      <table className="article-table">
        <thead>
          <tr>
            <th scope="col">Title</th>
            <th scope="col">Journal</th>
            <th scope="col">Year</th>
            <th scope="col">Topics</th>
            <th scope="col">Abstract</th>
          </tr>
        </thead>
        <tbody>
          {items.map((article, index) => (
            <tr key={`${article.id}-${index}`}>
              <td><ArticleTitleButton article={article} onOpen={onOpen} /></td>
              <td>{article.journal ?? "[Journal]"}</td>
              <td>{article.publication_year ?? "[year]"}</td>
              <td><TopicChips article={article} topics={topics} /></td>
              <td><AbstractBadge article={article} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ArticleCards({ items, topics, onOpen }) {
  return (
    <div className="article-card-list">
      {items.map((article, index) => (
        <article className="article-result-card" key={`${article.id}-${index}`}>
          <ArticleTitleButton article={article} onOpen={onOpen} />
          <dl className="article-card-metadata">
            <div><dt>Journal</dt><dd>{article.journal ?? "[Journal]"}</dd></div>
            <div><dt>Year</dt><dd>{article.publication_year ?? "[year]"}</dd></div>
            <div><dt>Topics</dt><dd><TopicChips article={article} topics={topics} /></dd></div>
            <div><dt>Abstract</dt><dd><AbstractBadge article={article} /></dd></div>
          </dl>
        </article>
      ))}
    </div>
  );
}

function ArticleResults({ query, topics, status, onOpen }) {
  const response = query.data;
  const items = response?.items ?? [];

  return (
    <section className="article-results-section" aria-label="Article results">
      <DataState
        status={status}
        title={status === "empty" ? "No matching articles" : "Articles unavailable"}
        message={status === "empty" ? "No placeholder record matches these filters." : "Article results could not be loaded."}
        onRetry={() => query.refetch()}
      >
        <ArticleTable items={items} onOpen={onOpen} topics={topics} />
        <ArticleCards items={items} onOpen={onOpen} topics={topics} />
        <nav aria-label="Article result pages" className="article-pagination">
          <button
            className="button button-outline"
            disabled={!response?.has_previous}
            onClick={() => query.setPage(response.page - 1)}
            type="button"
          >
            Previous page
          </button>
          <span aria-live="polite">Page {response?.page ?? 1}</span>
          <button
            className="button button-outline"
            disabled={!response?.has_next}
            onClick={() => query.setPage(response.page + 1)}
            type="button"
          >
            Next page
          </button>
        </nav>
      </DataState>
    </section>
  );
}

export function ArticleExplorerPage() {
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(1);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selectedPmid, setSelectedPmid] = useState(null);
  const openerRef = useRef(null);

  const topicsQuery = useQuery({ queryKey: ["topics"], queryFn: () => apiRequest("/topics") });
  const topics = topicsQuery.data?.items ?? [];
  const articlesQuery = useQuery({
    queryKey: ["articles", filters, page],
    queryFn: () => apiRequest(buildArticlesPath(filters, page)),
  });
  const items = articlesQuery.data?.items ?? [];
  const status = getViewStatus(articlesQuery, topicsQuery, items);
  const detailQuery = useQuery({
    queryKey: ["article-detail", selectedPmid],
    queryFn: () => apiRequest(`/articles/${encodeURIComponent(selectedPmid)}`),
    enabled: selectedPmid !== null,
  });

  function updateFilter(name, value) {
    setFilters((current) => ({ ...current, [name]: value }));
    setPage(1);
  }

  function openArticle(article, event) {
    openerRef.current = event.currentTarget;
    setSelectedPmid(article.pmid);
  }

  function clearFilters() {
    setFilters(emptyFilters);
    setPage(1);
  }

  const detailStatus = detailQuery.isError
    ? "error"
    : detailQuery.isLoading
      ? "loading"
      : detailQuery.data ? "success" : "empty";

  return (
    <section className="article-explorer-page" aria-labelledby="articles-title">
      <header className="article-explorer-header">
        <div>
          <h1 id="articles-title">Abstract explorer</h1>
          <p>Search and filter articles from the topic collection.</p>
        </div>
        <span className="article-fixture-note">Placeholder article content</span>
      </header>

      <div className="article-filter-controls">
        <button
          aria-controls="article-filter-sheet"
          aria-expanded={filtersOpen}
          className="button button-outline mobile-filter-toggle"
          onClick={() => setFiltersOpen(true)}
          type="button"
        >
          Show filters
        </button>
        {filtersOpen ? <button aria-label="Close article filters" className="article-filter-backdrop" onClick={() => setFiltersOpen(false)} type="button" /> : null}
        <div
          aria-label={filtersOpen ? "Article filters" : undefined}
          aria-modal={filtersOpen ? "true" : undefined}
          className={`article-filter-sheet${filtersOpen ? " is-open" : ""}`}
          id="article-filter-sheet"
          role={filtersOpen ? "dialog" : undefined}
        >
          <ArticleFilters filters={filters} onChange={updateFilter} onClear={clearFilters} onClose={() => setFiltersOpen(false)} topics={topics} />
        </div>
      </div>
      <ArticleResults
        onOpen={openArticle}
        query={{ ...articlesQuery, setPage }}
        status={status}
        topics={topics}
      />

      <ArticleDetailDrawer
        article={detailQuery.data}
        onClose={() => setSelectedPmid(null)}
        open={selectedPmid !== null}
        returnFocusRef={openerRef}
        status={detailStatus}
        topics={topics}
        onRetry={() => detailQuery.refetch()}
      />
    </section>
  );
}
