export function DataState({ status, title, message, onRetry, children }) {
  if (status === "loading") {
    return (
      <div className="data-state data-state-loading" role="status" aria-label="Loading content">
        <span className="skeleton skeleton-heading" />
        <span className="skeleton skeleton-line" />
        <span className="skeleton skeleton-line skeleton-line-short" />
      </div>
    );
  }

  if (status === "error") {
    return (
      <div className="data-state data-state-error" role="alert">
        <h2>{title ?? "Something went wrong"}</h2>
        <p>{message ?? "This information could not be loaded."}</p>
        {onRetry ? <button className="button button-outline" onClick={onRetry} type="button">Try again</button> : null}
      </div>
    );
  }

  if (status === "empty") {
    return (
      <div className="data-state data-state-empty" role="status">
        <h2>{title ?? "No results"}</h2>
        {message ? <p>{message}</p> : null}
      </div>
    );
  }

  return status === "success" ? children ?? null : null;
}
