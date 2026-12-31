/** What to show while a page has no data yet, or could not get it. */
export default function LoadState({ loading, error, retry, what }) {
  if (error)
    return (
      <div className="load" role="alert">
        <p>{error.message}</p>
        {error.status !== 404 && (
          <button type="button" className="button button--quiet" onClick={retry}>
            Try again
          </button>
        )}
      </div>
    );
  return loading ? (
    <p className="load" role="status">
      Opening {what}…
    </p>
  ) : null;
}
