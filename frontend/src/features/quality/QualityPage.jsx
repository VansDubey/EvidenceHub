import { DataState } from "../../components/DataState.jsx";

export function QualityPage() {
  return (
    <section className="feature-page" aria-labelledby="page-title">
      <h1 id="page-title">Data quality</h1>
      <DataState status="empty" title="Quality results are coming next" message="The quality table is scheduled for F6." />
    </section>
  );
}
