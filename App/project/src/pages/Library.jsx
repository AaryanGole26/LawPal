import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import LoadState from "../components/LoadState";
import { Stamp } from "../components/Law";
import { useApi } from "../lib/useApi";
import { formatDate } from "../lib/text";

const SEARCH_DELAY_MS = 250;

export const SearchResults = ({ results, query }) =>
  results.length ? (
    <ol className="results">
      {results.map((r) => (
        <li key={`${r.act}-${r.n}`}>
          <Link to={`/library/${r.act}/${r.n}`}>
            <b>
              {r.short} {r.n}
            </b>{" "}
            {r.title}
          </Link>
          <Stamp status={r.status} />
          <p className="law">{r.snippet}…</p>
        </li>
      ))}
    </ol>
  ) : (
    <p className="load">Nothing in the library matches “{query}”. Try the words the law would use, or a section such as “138 NI Act”.</p>
  );

/** A search field whose value lives in the address bar, so results can be shared. */
export const useSearch = () => {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const [draft, setDraft] = useState(query);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (draft.trim() !== query) setParams(draft.trim() ? { q: draft.trim() } : {}, { replace: true });
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [draft, query, setParams]);

  return { query, draft, setDraft };
};

export default function Library() {
  const { query, draft, setDraft } = useSearch();
  const index = useApi("/library");
  const search = useApi(query ? `/library/search?q=${encodeURIComponent(query)}` : null);

  const domains = new Map();
  for (const act of index.data?.acts ?? []) domains.set(act.domain, [...(domains.get(act.domain) ?? []), act]);

  return (
    <main id="main" className="page">
      <h1>Library</h1>
      <p className="lead">
        The text of {index.data ? index.data.acts.length : "over 100"} central Acts. It is the same text LawPal answers from.
        {index.data && ` Last refreshed ${formatDate(index.data.refreshed)}.`}
      </p>
      <label className="search">
        <span>Search every section</span>
        <input type="search" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="tenant notice, 498A, gratuity…" />
      </label>
      {query ? (
        <>
          <LoadState {...search} what="results" />
          {search.data && <SearchResults results={search.data.results} query={query} />}
        </>
      ) : (
        <>
          <LoadState {...index} what="the library" />
          <div className="shelves">
            {[...domains].map(([domain, acts]) => (
              <section key={domain}>
                <h2>{domain}</h2>
                <ul>
                  {acts.map((act) => (
                    <li key={act.code}>
                      <Link to={`/library/${act.code}`}>{act.name}</Link> <Stamp status={act.status} />
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </>
      )}
    </main>
  );
}
