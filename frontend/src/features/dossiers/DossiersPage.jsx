import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Link, useParams } from "react-router-dom";
import { apiRequest } from "../../api/client.js";
import { useAuth } from "../../auth/AuthContext.jsx";
import { RoleGate } from "../../auth/RoleGate.jsx";
import { ArticleDetailDrawer } from "../../components/ArticleDetailDrawer.jsx";
import { DataState } from "../../components/DataState.jsx";

const dossierEditSchema = z.object({
  summary: z.string().trim().min(1, "Enter a summary."),
  supporting: z.array(z.object({ note: z.string().trim().min(1, "Enter an evidence note.") })),
  contradicting: z.array(z.object({ note: z.string().trim().min(1, "Enter an evidence note.") })),
});

const reviewSchema = z.object({
  comment: z.string().trim().min(1, "Enter a rejection comment."),
});

// TODO(F4): Verify this empty-state wording against the front-end brief.
const NO_CONTRADICTING_EVIDENCE_MESSAGE = "No contradicting evidence was retrieved for this dossier.";

const statusLabels = {
  draft: "Draft",
  pending_approval: "Pending",
  approved: "Approved",
  rejected: "Rejected",
};

function dossierPath(id) {
  return `/dossiers/${encodeURIComponent(id)}`;
}

function DossierStatusBadge({ status }) {
  return <span className={`dossier-status-badge is-${status}`}>{statusLabels[status] ?? "[Status]"}</span>;
}

export function DossiersPage() {
  const query = useQuery({ queryKey: ["dossiers"], queryFn: () => apiRequest("/dossiers") });
  const items = query.data?.items ?? [];
  const status = query.isError ? "error" : query.isLoading ? "loading" : items.length ? "success" : "empty";

  return (
    <section className="feature-page dossier-list-page" aria-labelledby="page-title">
      <header className="dossier-page-header">
        <div><p className="eyebrow">Evidence workspace</p><h1 id="page-title">Dossiers</h1></div>
        <span className="dossier-fixture-note">Placeholder dossiers</span>
      </header>
      <DataState
        status={status}
        title={status === "empty" ? "No dossiers" : "Dossiers unavailable"}
        message={status === "empty" ? "No dossier records are available." : "The dossier list could not be loaded."}
        onRetry={() => query.refetch()}
      >
        <ul className="dossier-list">
          {items.map((dossier) => (
            <li className="dossier-list-item" key={dossier.id}>
              <Link className="dossier-list-link" to={dossierPath(dossier.id)}>
                <span className="dossier-list-copy">
                  <strong>{dossier.title}</strong>
                  <span>{dossier.summary}</span>
                  <small>Topic ID {dossier.topic_id} · Updated {dossier.updated_at}</small>
                </span>
                <DossierStatusBadge status={dossier.status} />
              </Link>
            </li>
          ))}
        </ul>
      </DataState>
    </section>
  );
}

function EvidenceRows({ kind, records, articles, onOpenArticle }) {
  const isSupporting = kind === "supporting";
  if (!records.length) {
    return (
      <p className={`dossier-empty-evidence ${isSupporting ? "is-supporting" : "is-contradicting"}`}>
        {isSupporting
          ? "No supporting evidence has been added."
          : NO_CONTRADICTING_EVIDENCE_MESSAGE}
      </p>
    );
  }

  return (
    <ul className={`dossier-evidence-list ${isSupporting ? "is-supporting" : "is-contradicting"}`}>
      {records.map((record, index) => (
        <li className="dossier-evidence-row" key={`${kind}-${index}`}>
          <p>{record.note}</p>
          <div className="dossier-citations" aria-label="Retrieved citation PMIDs">
            {record.pmids.map((pmid) => {
              const article = articles.find((item) => item.pmid === pmid);
              return article ? (
                <button className="citation-chip dossier-citation-button" key={pmid} onClick={() => onOpenArticle(pmid)} type="button">
                  PMID {pmid}
                </button>
              ) : (
                <span className="citation-chip" key={pmid}>PMID {pmid}</span>
              );
            })}
            {!record.pmids.length ? <span className="dossier-no-citations">No retrieved citation records</span> : null}
          </div>
        </li>
      ))}
    </ul>
  );
}

function EvidenceEditor({ dossier, onSave, isSaving, saveError }) {
  const form = useForm({
    defaultValues: {
      summary: dossier.summary,
      supporting: dossier.supporting.map(({ note }) => ({ note })),
      contradicting: dossier.contradicting.map(({ note }) => ({ note })),
    },
  });

  useEffect(() => {
    form.reset({
      summary: dossier.summary,
      supporting: dossier.supporting.map(({ note }) => ({ note })),
      contradicting: dossier.contradicting.map(({ note }) => ({ note })),
    });
  }, [dossier, form]);

  const submit = form.handleSubmit((values) => {
    form.clearErrors();
    const parsed = dossierEditSchema.safeParse(values);
    if (!parsed.success) {
      parsed.error.issues.forEach((issue) => form.setError(issue.path.join("."), { type: "manual", message: issue.message }));
      return;
    }
    onSave({
      summary: parsed.data.summary,
      supporting: dossier.supporting.map((record, index) => ({ ...record, note: parsed.data.supporting[index].note })),
      contradicting: dossier.contradicting.map((record, index) => ({ ...record, note: parsed.data.contradicting[index].note })),
    });
  });

  return (
    <form className="dossier-editor" onSubmit={submit}>
      <label className="dossier-field-label" htmlFor="dossier-summary">Summary</label>
      <textarea id="dossier-summary" {...form.register("summary")} rows={4} />
      {form.formState.errors.summary ? <p className="dossier-field-error">{form.formState.errors.summary.message}</p> : null}

      <div className="dossier-evidence-edit-grid">
        {["supporting", "contradicting"].map((kind) => (
          <fieldset className={`dossier-evidence-edit ${kind === "supporting" ? "is-supporting" : "is-contradicting"}`} key={kind}>
            <legend>{kind === "supporting" ? "Supporting evidence notes" : "Contradicting evidence notes"}</legend>
            {dossier[kind].length ? dossier[kind].map((record, index) => (
              <div className="dossier-note-editor" key={`${kind}-${index}`}>
                <label htmlFor={`${kind}-note-${index}`}>Evidence note {index + 1}</label>
                <textarea id={`${kind}-note-${index}`} {...form.register(`${kind}.${index}.note`)} rows={3} />
                {form.formState.errors[kind]?.[index]?.note ? <p className="dossier-field-error">{form.formState.errors[kind][index].note.message}</p> : null}
                <p className="dossier-readonly-citations">
                  Retrieved PMIDs: {record.pmids.length ? record.pmids.map((pmid) => <span className="mono-id" key={pmid}>{pmid} </span>) : "None"}
                </p>
              </div>
            )) : <p className="dossier-tab-empty">No retrieved evidence notes.</p>}
          </fieldset>
        ))}
      </div>
      {saveError ? <p className="dossier-field-error" role="alert">Changes could not be saved.</p> : null}
      <button className="button button-primary dossier-save-button" disabled={isSaving} type="submit">
        {isSaving ? "Saving…" : "Save evidence notes"}
      </button>
    </form>
  );
}

function DossierTabs({ activeTab, onChange }) {
  return (
    <div className="dossier-tabs" role="tablist" aria-label="Dossier detail sections">
      {["Evidence", "Agent trace", "Audit log"].map((tab) => (
        <button
          aria-selected={activeTab === tab}
          className={`dossier-tab${activeTab === tab ? " is-active" : ""}`}
          id={`tab-${tab.toLowerCase().replaceAll(" ", "-")}`}
          key={tab}
          onClick={() => onChange(tab)}
          role="tab"
          type="button"
        >
          {tab}
        </button>
      ))}
    </div>
  );
}

function AgentTrace({ steps }) {
  return steps.length ? (
    <ol className="dossier-trace-list">
      {steps.map((step) => (
        <li key={step.number}>
          <span className="dossier-trace-number">{step.number}</span>
          <div><strong>{step.tool}</strong><p>{step.output}</p><small>Status: {step.status}</small></div>
        </li>
      ))}
    </ol>
  ) : <p className="dossier-tab-empty">[No agent trace available]</p>;
}

function AuditLog({ dossierId }) {
  const query = useQuery({
    queryKey: ["dossier-audit", dossierId],
    queryFn: () => apiRequest(`${dossierPath(dossierId)}/audit`),
  });
  const entries = query.data?.items ?? [];
  const status = query.isError ? "error" : query.isLoading ? "loading" : entries.length ? "success" : "empty";

  return (
    <DataState status={status} title={status === "empty" ? "No audit entries" : "Audit log unavailable"}
      message={status === "empty" ? "No audit events are recorded for this placeholder dossier." : "The audit log could not be loaded."}
      onRetry={() => query.refetch()}>
      <ol className="dossier-audit-list">
        {entries.map((entry) => (
          <li key={entry.id}>
            <strong>{entry.action}</strong><span>{entry.user} · {entry.created_at}</span>
            {entry.comment ? <p>{entry.comment}</p> : null}
          </li>
        ))}
      </ol>
    </DataState>
  );
}

function ReviewActions({ approve, reject, isApproving, isRejecting, actionError }) {
  const form = useForm({ defaultValues: { comment: "" } });
  const submitReject = form.handleSubmit(({ comment }) => {
    form.clearErrors();
    const parsed = reviewSchema.safeParse({ comment });
    if (!parsed.success) {
      parsed.error.issues.forEach((issue) => form.setError(issue.path.join("."), { type: "manual", message: issue.message }));
      return;
    }
    reject(parsed.data);
  });

  return (
    <section aria-labelledby="review-actions-heading" className="dossier-review-actions">
      <h3 id="review-actions-heading">Approver actions</h3>
      <button className="button button-primary" disabled={isApproving || isRejecting} onClick={approve} type="button">
        {isApproving ? "Approving…" : "Approve dossier"}
      </button>
      <form className="dossier-reject-form" onSubmit={submitReject}>
        <label htmlFor="reject-comment">Rejection comment</label>
        <textarea id="reject-comment" rows={3} {...form.register("comment")} />
        {form.formState.errors.comment ? <p className="dossier-field-error">{form.formState.errors.comment.message}</p> : null}
        <button className="button dossier-reject-button" disabled={isApproving || isRejecting} type="submit">
          {isRejecting ? "Rejecting…" : "Reject dossier"}
        </button>
      </form>
      {actionError ? <p className="dossier-field-error" role="alert">The review action could not be completed.</p> : null}
    </section>
  );
}

function DossierDetailContent({ dossier, topics, articles, activeTab, setActiveTab, saveMutation, approveMutation, rejectMutation, userRole, onOpenArticle }) {
  const supportCount = dossier.supporting.reduce((count, record) => count + record.pmids.length, 0);
  const contradictionCount = dossier.contradicting.reduce((count, record) => count + record.pmids.length, 0);
  const topic = topics.find((item) => item.id === dossier.topic_id);

  return (
    <>
      <header className="dossier-detail-header">
        <div><Link className="dossier-back-link" to="/dossiers">← All dossiers</Link><p className="eyebrow">{topic?.gene_name ?? "[Topic]"} · Dossier</p><h1 id="page-title">{dossier.title}</h1><p className="dossier-summary-readonly">{dossier.summary}</p></div>
        <DossierStatusBadge status={dossier.status} />
      </header>

      <div className="dossier-detail-columns">
        <section className="dossier-evidence-column support-column" aria-labelledby="supporting-heading">
          <header><span aria-hidden="true" className="dossier-column-dot" /><div><h2 id="supporting-heading">Supporting evidence</h2><p>{supportCount} retrieved citation record{supportCount === 1 ? "" : "s"}</p></div></header>
          <EvidenceRows articles={articles} kind="supporting" onOpenArticle={onOpenArticle} records={dossier.supporting} />
        </section>

        <section className="dossier-evidence-column contradicting-column" aria-labelledby="contradicting-heading">
          <header><span aria-hidden="true" className="dossier-column-dot" /><div><h2 id="contradicting-heading">Contradicting evidence</h2><p>{contradictionCount} retrieved citation record{contradictionCount === 1 ? "" : "s"}</p></div></header>
          <EvidenceRows articles={articles} kind="contradicting" onOpenArticle={onOpenArticle} records={dossier.contradicting} />
        </section>

        <aside className="dossier-side-column">
          <section className="dossier-balance-card" aria-labelledby="balance-heading">
            <h2 id="balance-heading">Evidence balance</h2>
            <div className="dossier-balance-counts"><span className="support-surface">Supporting <strong>{supportCount}</strong></span><span className="contra-surface">Contradicting <strong>{contradictionCount}</strong></span></div>
            <p>Counts reflect retrieved citation records.</p>
          </section>

          <RoleGate userRole={userRole}>
            {dossier.status === "pending_approval" ? (
              <ReviewActions
                actionError={approveMutation.isError || rejectMutation.isError}
                approve={() => approveMutation.mutate()}
                isApproving={approveMutation.isPending}
                isRejecting={rejectMutation.isPending}
                reject={(body) => rejectMutation.mutate(body)}
              />
            ) : null}
          </RoleGate>

          <section className="dossier-tabs-card">
            <DossierTabs activeTab={activeTab} onChange={setActiveTab} />
            <div aria-labelledby={`tab-${activeTab.toLowerCase().replaceAll(" ", "-")}`} className="dossier-tab-panel" role="tabpanel">
              {activeTab === "Evidence" ? (
                <EvidenceEditor dossier={dossier} isSaving={saveMutation.isPending} onSave={(values) => saveMutation.mutate(values)} saveError={saveMutation.isError} />
              ) : activeTab === "Agent trace" ? (
                <AgentTrace steps={dossier.agent_trace ?? []} />
              ) : <AuditLog dossierId={dossier.id} />}
            </div>
          </section>
        </aside>
      </div>
    </>
  );
}

export function DossierDetailPage() {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState("Evidence");
  const [selectedPmid, setSelectedPmid] = useState(null);
  const dossierQuery = useQuery({ queryKey: ["dossier", id], queryFn: () => apiRequest(dossierPath(id)) });
  const topicsQuery = useQuery({ queryKey: ["topics"], queryFn: () => apiRequest("/topics") });
  const articlesQuery = useQuery({ queryKey: ["articles-for-evidence"], queryFn: () => apiRequest("/articles?page=1&page_size=20") });
  const dossier = dossierQuery.data;

  const saveMutation = useMutation({
    mutationFn: (body) => apiRequest(dossierPath(id), { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: (updated) => queryClient.setQueryData(["dossier", id], updated),
  });
  const approveMutation = useMutation({
    mutationFn: () => apiRequest(`${dossierPath(id)}/approve`, { method: "POST", body: JSON.stringify({}) }),
    onSuccess: (updated) => queryClient.setQueryData(["dossier", id], updated),
  });
  const rejectMutation = useMutation({
    mutationFn: (body) => apiRequest(`${dossierPath(id)}/reject`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (updated) => queryClient.setQueryData(["dossier", id], updated),
  });

  const status = dossierQuery.isError || topicsQuery.isError || articlesQuery.isError
    ? "error"
    : dossierQuery.isLoading || topicsQuery.isLoading || articlesQuery.isLoading
      ? "loading"
      : dossier ? "success" : "empty";
  const topics = topicsQuery.data?.items ?? [];
  const articles = articlesQuery.data?.items ?? [];
  const articleQuery = useQuery({
    queryKey: ["article-detail", selectedPmid],
    queryFn: () => apiRequest(`/articles/${encodeURIComponent(selectedPmid)}`),
    enabled: Boolean(selectedPmid),
  });

  return (
    <section className="feature-page dossier-detail-page" aria-labelledby="page-title">
      <DataState
        status={status}
        title={status === "empty" ? "Dossier not found" : "Dossier unavailable"}
        message={status === "empty" ? "This placeholder dossier has no detail record." : "The dossier could not be loaded."}
        onRetry={() => { dossierQuery.refetch(); topicsQuery.refetch(); articlesQuery.refetch(); }}
      >
        {dossier ? <DossierDetailContent
          activeTab={activeTab}
          articles={articles}
          approveMutation={approveMutation}
          dossier={dossier}
          rejectMutation={rejectMutation}
          saveMutation={saveMutation}
          setActiveTab={setActiveTab}
          topics={topics}
          userRole={user?.role}
          onOpenArticle={setSelectedPmid}
        /> : null}
      </DataState>
      <ArticleDetailDrawer
        open={Boolean(selectedPmid)}
        article={articleQuery.data}
        status={articleQuery.isError ? "error" : articleQuery.isLoading ? "loading" : articleQuery.data ? "success" : "empty"}
        topics={topics}
        onClose={() => setSelectedPmid(null)}
        onRetry={() => articleQuery.refetch()}
      />
    </section>
  );
}
