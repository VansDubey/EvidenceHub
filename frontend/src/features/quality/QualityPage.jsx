import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "../../api/client.js";
import { DataState } from "../../components/DataState.jsx";

const statusLabels = { pass: "Pass", fail: "Fail", placeholder: "Placeholder" };

function QualityStatusBadge({ status }) {
  return <span className={`quality-status-badge is-${status}`}>{statusLabels[status] ?? "[Status]"}</span>;
}

function QualityTable({ items }) {
  return (
    <div className="quality-table-wrap">
      <table className="quality-table">
        <thead>
          <tr>
            <th scope="col">Check name</th>
            <th scope="col">Checked</th>
            <th scope="col">Passed</th>
            <th scope="col">Failed</th>
            <th scope="col">Last run</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={`${item.name}-${index}`}>
              <th scope="row">{item.name}</th>
              <td>{item.checked}</td>
              <td>{item.passed}</td>
              <td>{item.failed}</td>
              <td>{item.last_run}</td>
              <td><QualityStatusBadge status={item.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function QualityCards({ items }) {
  return (
    <ul className="quality-card-list">
      {items.map((item, index) => (
        <li className="quality-card" key={`${item.name}-${index}`}>
          <div className="quality-card-heading"><h2>{item.name}</h2><QualityStatusBadge status={item.status} /></div>
          <dl>
            <div><dt>Checked</dt><dd>{item.checked}</dd></div>
            <div><dt>Passed</dt><dd>{item.passed}</dd></div>
            <div><dt>Failed</dt><dd>{item.failed}</dd></div>
            <div><dt>Last run</dt><dd>{item.last_run}</dd></div>
          </dl>
        </li>
      ))}
    </ul>
  );
}

export function QualityPage() {
  const query = useQuery({ queryKey: ["quality"], queryFn: () => apiRequest("/quality") });
  const items = query.data?.items ?? [];
  const status = query.isError ? "error" : query.isLoading ? "loading" : items.length ? "success" : "empty";

  return (
    <section className="feature-page quality-page" aria-labelledby="page-title">
      <header className="quality-page-header">
        <div><p className="eyebrow">Validation checks</p><h1 id="page-title">Data quality</h1></div>
        <span className="quality-placeholder-note">Placeholder quality results</span>
      </header>
      <DataState
        status={status}
        title={status === "empty" ? "No quality checks" : "Quality checks unavailable"}
        message={status === "empty" ? "No quality check records are available." : "Quality checks could not be loaded."}
        onRetry={() => query.refetch()}
      >
        <QualityTable items={items} />
        <QualityCards items={items} />
      </DataState>
    </section>
  );
}
