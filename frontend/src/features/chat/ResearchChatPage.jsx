import { DataState } from "../../components/DataState.jsx";

export function ResearchChatPage() {
  return (
    <section className="feature-page" aria-labelledby="page-title">
      <h1 id="page-title">Research chat</h1>
      <DataState status="empty" title="Chat content is coming next" message="Cited answers and agent steps are scheduled for F5." />
    </section>
  );
}
