import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiRequest } from "../../api/client.js";
import { ArticleDetailDrawer } from "../../components/ArticleDetailDrawer.jsx";
import { DataState } from "../../components/DataState.jsx";

// TODO(F5): Replace this temporary text with the exact not-found wording from the front-end brief.
const NO_SOURCE_MESSAGE = "No supporting sources were found in the embedded sample of 8,000 abstracts.";

function createMessageId(role) {
  return `${role}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function SourceCitation({ citation, onOpen }) {
  return (
    <button className="citation-chip chat-citation-button" onClick={() => onOpen(citation.pmid)} type="button">
      PMID <span className="mono-id">{citation.pmid}</span>
    </button>
  );
}

function UserBubble({ message }) {
  return (
    <article className="chat-user-message" aria-label="Your question">
      <p>{message.text}</p>
    </article>
  );
}

function AssistantCard({ message, onOpenArticle, onCreateDossier, isCreating, createdDossierId }) {
  return (
    <article className={`chat-assistant-card${message.not_found ? " is-not-found" : ""}`} aria-label="Assistant response">
      <p className="chat-response-label">Placeholder answer</p>
      <p className="chat-answer-text">{message.text}</p>
      {message.not_found ? (
        <div className="chat-not-found-treatment" role="status">
          <strong>No sources found</strong>
          <p>{NO_SOURCE_MESSAGE}</p>
        </div>
      ) : null}
      {message.citations.length ? (
        <div className="chat-citation-row" aria-label="Answer citations">
          {message.citations.map((citation, index) => (
            <SourceCitation citation={citation} key={`${citation.pmid}-${index}`} onOpen={onOpenArticle} />
          ))}
        </div>
      ) : null}
      <div className="chat-assistant-actions">
        <button className="button button-outline" disabled={isCreating} onClick={() => onCreateDossier(message)} type="button">
          {isCreating ? "Creating dossier…" : "Create dossier from this question"}
        </button>
        {createdDossierId ? <Link className="chat-created-link" to={`/dossiers/${encodeURIComponent(createdDossierId)}`}>Open created dossier</Link> : null}
      </div>
    </article>
  );
}

function SourcePanel({ assistant, onOpenArticle, dataStatus, onRetry }) {
  const citations = assistant?.citations ?? [];
  const status = dataStatus ?? (!assistant ? "empty" : citations.length ? "success" : "empty");

  return (
    <section className="chat-side-section" aria-labelledby="chat-sources-heading">
      <header className="chat-side-heading">
        <div><p className="eyebrow">Retrieved records</p><h2 id="chat-sources-heading">Sources</h2></div>
        {citations.length ? <span className="chat-count-badge">{citations.length}</span> : null}
      </header>
      <DataState
        status={status}
        title={status === "error" ? "Sources unavailable" : assistant?.not_found ? "No sources found" : "Sources will appear here"}
        message={status === "error" ? "The placeholder source records could not be loaded." : assistant?.not_found ? NO_SOURCE_MESSAGE : "Ask a question to see placeholder source records."}
        onRetry={onRetry}
      >
        <ul className="chat-source-list">
          {citations.map((citation, index) => (
            <li className="chat-source-card" key={`${citation.pmid}-${index}`}>
              <button className="chat-source-title" onClick={() => onOpenArticle(citation.pmid)} type="button">{citation.title}</button>
              <p>{citation.journal ?? "[Journal]"}{citation.year ? ` · ${citation.year}` : " · [year]"}</p>
              <span className="chat-source-pmid mono-id">PMID {citation.pmid}</span>
            </li>
          ))}
        </ul>
      </DataState>
    </section>
  );
}

function AgentStepsPanel({ assistant, visible, dataStatus }) {
  const steps = assistant?.steps ?? [];
  return (
    <section className="chat-side-section chat-agent-section" aria-labelledby="chat-agent-heading">
      <header className="chat-side-heading">
        <div><p className="eyebrow">Process</p><h2 id="chat-agent-heading">Agent steps</h2></div>
        <span className="chat-count-badge">{steps.length}</span>
      </header>
      {visible ? (
        <DataState
          status={dataStatus ?? (steps.length ? "success" : "empty")}
          title="Agent steps unavailable"
          message={dataStatus === "error" ? "The agent trace could not be loaded." : "[No agent steps available]"}
        >
          <ol className="chat-step-list">
            {steps.map((step) => (
              <li className="chat-step-card" key={step.number}>
                <span className="chat-step-number">{step.number}</span>
                <div><strong>{step.tool}</strong><p>{step.output}</p><small>Status: {step.status}</small></div>
              </li>
            ))}
          </ol>
        </DataState>
      ) : <p className="chat-panel-empty">Agent trace is hidden.</p>}
    </section>
  );
}

export function ResearchChatPage() {
  const [topicId, setTopicId] = useState("");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [createdDossierIds, setCreatedDossierIds] = useState({});
  const [showAgentSteps, setShowAgentSteps] = useState(false);
  const [researchPanelOpen, setResearchPanelOpen] = useState(false);
  const [selectedPmid, setSelectedPmid] = useState(null);
  const formRef = useRef(null);
  const questionRef = useRef(null);
  const messagesRef = useRef(null);

  const topicsQuery = useQuery({ queryKey: ["topics"], queryFn: () => apiRequest("/topics") });
  const topics = topicsQuery.data?.items ?? [];
  const chatMutation = useMutation({
    mutationFn: (body) => apiRequest("/chat", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (response) => {
      setMessages((current) => [...current, {
        ...response,
        local_id: createMessageId("assistant"),
        citations: response.citations ?? [],
        steps: response.steps ?? [],
      }]);
    },
  });
  const dossierMutation = useMutation({
    mutationFn: ({ assistant }) => apiRequest("/dossiers/draft", {
      method: "POST",
      body: JSON.stringify({
        title: assistant.question || "[Dossier title]",
        summary: assistant.text,
        topic_id: assistant.topic_id ?? (topicId ? Number(topicId) : topics[0]?.id ?? 1),
        supporting: assistant.citations.map((citation) => ({ note: "[Evidence note]", pmids: [citation.pmid] })),
        contradicting: [],
      }),
    }),
    onSuccess: (dossier, variables) => {
      setCreatedDossierIds((current) => ({ ...current, [variables.assistant.local_id]: dossier.id }));
    },
  });

  const latestAssistant = useMemo(() => [...messages].reverse().find((message) => message.role === "assistant") ?? null, [messages]);
  const articleQuery = useQuery({
    queryKey: ["article-detail", selectedPmid],
    queryFn: () => apiRequest(`/articles/${encodeURIComponent(selectedPmid)}`),
    enabled: Boolean(selectedPmid),
  });

  useEffect(() => {
    function handleSlashFocus(event) {
      const target = event.target;
      const typingInField = target?.nodeType === 1 && (
        target.matches("input, textarea, select") || target.isContentEditable || target.closest("[contenteditable='true']")
      );
      if (event.key === "/" && !typingInField && !event.altKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        questionRef.current?.focus();
      }
    }
    document.addEventListener("keydown", handleSlashFocus);
    return () => document.removeEventListener("keydown", handleSlashFocus);
  }, []);

  useEffect(() => {
    if (messagesRef.current) messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
  }, [messages, chatMutation.isPending]);

  function submitQuestion(event) {
    event.preventDefault();
    const trimmedQuestion = question.trim();
    if (!trimmedQuestion || chatMutation.isPending) return;
    setMessages((current) => [...current, {
      local_id: createMessageId("user"), role: "user", text: trimmedQuestion, citations: [], steps: [],
    }]);
    setQuestion("");
    chatMutation.mutate({ question: trimmedQuestion, topic_id: topicId ? Number(topicId) : null });
  }

  function createDossier(assistant) {
    dossierMutation.mutate({ assistant });
  }

  function retryChat() {
    const lastQuestion = [...messages].reverse().find((message) => message.role === "user");
    if (lastQuestion) {
      chatMutation.mutate({ question: lastQuestion.text, topic_id: topicId ? Number(topicId) : null });
    } else {
      chatMutation.reset();
    }
  }

  const topicStatus = topicsQuery.isError ? "error" : topicsQuery.isLoading ? "loading" : topics.length ? "success" : "empty";
  const conversationStatus = chatMutation.isError ? "error" : messages.length ? "success" : "empty";

  return (
    <section className="feature-page research-chat-page" aria-labelledby="page-title">
      <header className="chat-page-header">
        <div><p className="eyebrow">Embedded abstract sample</p><h1 id="page-title">Research chat</h1></div>
        <span className="chat-placeholder-label">Placeholder answers and sources</span>
      </header>

      <button
        aria-expanded={researchPanelOpen}
        className="button button-outline chat-mobile-panel-toggle"
        onClick={() => setResearchPanelOpen(true)}
        type="button"
      >
        Show sources and agent steps
      </button>

      <div className="research-chat-layout">
        <section className="chat-conversation-column" aria-label="Conversation">
          <div className="chat-conversation-list" ref={messagesRef} aria-live="polite">
            <DataState
              status={conversationStatus}
              title={chatMutation.isError ? "Chat response unavailable" : "Start a conversation"}
              message={chatMutation.isError ? "The placeholder answer could not be loaded. Try again." : "Ask a research question to see a placeholder answer."}
              onRetry={retryChat}
            >
              {messages.map((message, index) => message.role === "user" ? (
                <UserBubble key={message.local_id ?? `${message.role}-${index}`} message={message} />
              ) : (
                <AssistantCard
                  createdDossierId={createdDossierIds[message.local_id] ?? null}
                  isCreating={dossierMutation.isPending}
                  key={message.local_id ?? `${message.role}-${index}`}
                  message={message}
                  onCreateDossier={createDossier}
                  onOpenArticle={setSelectedPmid}
                />
              ))}
              {chatMutation.isPending ? <p className="chat-pending" role="status">Loading placeholder answer…</p> : null}
              {dossierMutation.isError ? <p className="chat-action-error" role="alert">The placeholder dossier could not be created.</p> : null}
              {dossierMutation.isSuccess ? <p className="chat-action-success" role="status">Placeholder dossier created.</p> : null}
            </DataState>
          </div>

          <form className="chat-composer" onSubmit={submitQuestion} ref={formRef}>
            <DataState
              status={topicStatus}
              title="Topics unavailable"
              message="Topic choices could not be loaded."
              onRetry={() => topicsQuery.refetch()}
            >
              <label className="chat-topic-field" htmlFor="chat-topic-select">
                <span>Topic</span>
                <select id="chat-topic-select" onChange={(event) => setTopicId(event.target.value)} value={topicId}>
                  <option value="">All topics</option>
                  {topics.map((topic) => <option key={topic.id} value={topic.id}>{topic.gene_name}</option>)}
                </select>
              </label>
            </DataState>
            <label className="chat-question-field" htmlFor="chat-question">
              <span className="sr-only">Question</span>
              <input
                autoComplete="off"
                id="chat-question"
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    formRef.current?.requestSubmit();
                  }
                }}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Ask a question about the evidence…"
                ref={questionRef}
                value={question}
              />
            </label>
            <button className="button button-primary chat-send-button" disabled={!question.trim() || chatMutation.isPending} type="submit">
              {chatMutation.isPending ? "Sending…" : "Send"}
            </button>
          </form>
        </section>

        {researchPanelOpen ? <button aria-label="Close sources and agent steps" className="chat-panel-backdrop" onClick={() => setResearchPanelOpen(false)} type="button" /> : null}
        <aside
          aria-label="Sources and agent steps"
          aria-modal={researchPanelOpen ? "true" : undefined}
          className={`chat-research-panel${researchPanelOpen ? " is-open" : ""}`}
          role={researchPanelOpen ? "dialog" : undefined}
        >
          <button aria-label="Close sources and agent steps" className="chat-panel-close" onClick={() => setResearchPanelOpen(false)} type="button">Close</button>
          <SourcePanel
            assistant={latestAssistant}
            dataStatus={chatMutation.isError ? "error" : chatMutation.isPending ? "loading" : undefined}
            onOpenArticle={setSelectedPmid}
            onRetry={retryChat}
          />
          <div className="chat-trace-control-row">
            <button
              aria-pressed={showAgentSteps}
              className="button button-outline chat-trace-toggle"
              onClick={() => setShowAgentSteps((visible) => !visible)}
              type="button"
            >
              {showAgentSteps ? "Hide agent steps" : "Show agent steps"}
            </button>
          </div>
          <AgentStepsPanel
            assistant={latestAssistant}
            dataStatus={chatMutation.isError ? "error" : chatMutation.isPending ? "loading" : undefined}
            visible={showAgentSteps}
          />
        </aside>
      </div>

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
