import { useEffect, useRef } from "react";
import { DataState } from "./DataState.jsx";

function displayPrecision(precision) {
  const labels = {
    day: "Exact date",
    month: "Month known",
    year: "Year only",
    unknown: "Unknown",
  };
  return labels[precision] ?? "Unknown";
}

function ArticleLinks({ article }) {
  const hasValidPmid = /^\d+$/.test(article.pmid);
  const doiUrl = article.doi ? `https://doi.org/${encodeURIComponent(article.doi)}` : null;

  return (
    <div className="article-detail-links" aria-label="Source links">
      {doiUrl ? (
        <a href={doiUrl} rel="noreferrer" target="_blank">DOI {article.doi}</a>
      ) : (
        <span className="article-link-placeholder">DOI link unavailable for placeholder record</span>
      )}
      {hasValidPmid ? (
        <a href={`https://pubmed.ncbi.nlm.nih.gov/${article.pmid}/`} rel="noreferrer" target="_blank">
          Open PubMed record
        </a>
      ) : (
        <span className="article-link-placeholder">PubMed link unavailable for placeholder PMID</span>
      )}
    </div>
  );
}

function ArticleDetailContent({ article, topics }) {
  const abstractSections = article.abstract_sections?.length
    ? article.abstract_sections
    : article.abstract
      ? [{ label: "Abstract", text: article.abstract }]
      : [];
  const articleTopics = article.topic_ids
    .map((topicId) => topics.find((topic) => topic.id === topicId))
    .filter(Boolean);

  return (
    <div className="article-detail-content">
      <header className="article-detail-heading">
        <p className="article-detail-kicker">Article details</p>
        <h2 id="article-detail-title">{article.title}</h2>
        <p className="article-detail-pmid mono-id">PMID {article.pmid}</p>
      </header>

      <section className="article-detail-section" aria-labelledby="detail-metadata-title">
        <h3 id="detail-metadata-title">Publication details</h3>
        <dl className="article-detail-metadata">
          <div><dt>Journal</dt><dd>{article.journal ?? "[Journal]"}</dd></div>
          <div><dt>Publication year</dt><dd>{article.publication_year ?? "[year]"}</dd></div>
          <div><dt>Date precision</dt><dd><span className="date-precision-tag">{displayPrecision(article.date_precision)}</span></dd></div>
          <div><dt>Publication type</dt><dd>{article.publication_type.join(", ") || "[Publication type]"}</dd></div>
          <div><dt>Topics</dt><dd>{articleTopics.length ? articleTopics.map((topic) => topic.gene_name).join(", ") : "[Topic]"}</dd></div>
        </dl>
      </section>

      <section className="article-detail-section" aria-labelledby="detail-abstract-title">
        <h3 id="detail-abstract-title">Abstract</h3>
        {abstractSections.length ? (
          <div className="abstract-sections">
            {abstractSections.map((section, index) => (
              <section className="abstract-section" key={`${section.label}-${index}`}>
                <h4>{section.label}</h4>
                <p>{section.text}</p>
              </section>
            ))}
          </div>
        ) : <p className="article-detail-empty-copy">No abstract is available for this record.</p>}
      </section>

      <section className="article-detail-section" aria-labelledby="detail-authors-title">
        <h3 id="detail-authors-title">Authors</h3>
        <ul className="article-author-list">
          {article.authors.length ? article.authors.map((author, index) => <li key={`${author}-${index}`}>{author}</li>) : <li>[Author information unavailable]</li>}
        </ul>
      </section>

      <section className="article-detail-section" aria-labelledby="detail-mesh-title">
        <h3 id="detail-mesh-title">MeSH terms</h3>
        <div className="article-mesh-chips">
          {article.mesh_terms.length
            ? article.mesh_terms.map((term, index) => <span className="article-mesh-chip" key={`${term}-${index}`}>{term}</span>)
            : <span className="article-detail-empty-copy">[MeSH terms unavailable]</span>}
        </div>
      </section>

      <ArticleLinks article={article} />
    </div>
  );
}

/** Reusable drawer. Pass the opener ref to restore keyboard focus on close. */
export function ArticleDetailDrawer({ open, article, status, topics = [], onClose, onRetry, returnFocusRef }) {
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return undefined;
    const returnTarget = returnFocusRef?.current ?? document.activeElement;
    dialogRef.current?.focus();

    function handleKeyDown(event) {
      if (event.key === "Escape") onCloseRef.current?.();
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      if (returnTarget?.isConnected) returnTarget.focus();
    };
  }, [open, returnFocusRef]);

  if (!open) return null;

  return (
    <div
      className="article-drawer-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <aside
        aria-label={article ? undefined : "Article details"}
        aria-labelledby={article ? "article-detail-title" : undefined}
        aria-modal="true"
        className="article-detail-drawer"
        ref={dialogRef}
        role="dialog"
        tabIndex={-1}
      >
        <button aria-label="Close article details" className="article-drawer-close" onClick={onClose} type="button">
          <svg aria-hidden="true" height="18" viewBox="0 0 18 18" width="18">
            <path d="m4 4 10 10M14 4 4 14" fill="none" stroke="currentColor" strokeLinecap="round" strokeWidth="1.8" />
          </svg>
        </button>
        <DataState
          status={status}
          title={status === "empty" ? "No article details" : "Article unavailable"}
          message={status === "empty" ? "No detail record was returned for this PMID." : "The article details could not be loaded."}
          onRetry={onRetry}
        >
          {article ? <ArticleDetailContent article={article} topics={topics} /> : null}
        </DataState>
      </aside>
    </div>
  );
}
