import { Link, useParams } from "react-router-dom";
import LoadState from "../components/LoadState";
import { Stamp } from "../components/Law";
import { SearchResults, useSearch } from "./Library";
import { useApi } from "../lib/useApi";

export default function Act() {
  const { act } = useParams();
  const { query, draft, setDraft } = useSearch();
  const { data, ...state } = useApi(`/library/${encodeURIComponent(act)}`);
  const search = useApi(query ? `/library/search?act=${encodeURIComponent(act)}&q=${encodeURIComponent(query)}` : null);
  const word = act.toUpperCase() === "COI" ? "article" : "section";

  return (
    <main id="main" className="page">
      <p className="crumbs">
        <Link to="/library">Library</Link>
      </p>
      <LoadState {...state} what="the Act" />
      {data && (
        <>
          <h1>
            {data.name} <Stamp status={data.status} />
          </h1>
          <p className="lead">{data.statusLine}</p>
          {data.updates.length > 0 && (
            <ul className="notices">
              {data.updates.map((u) => (
                <li key={u.id}>
                  <Link to={`/changes#${u.id}`}>{u.title}</Link>
                </li>
              ))}
            </ul>
          )}
          <label className="search">
            <span>Search in this Act</span>
            <input type="search" value={draft} onChange={(e) => setDraft(e.target.value)} />
          </label>
          {query ? (
            <>
              <LoadState {...search} what="results" />
              {search.data && <SearchResults results={search.data.results} query={query} />}
            </>
          ) : (
            data.chapters.map((chapter, index) => (
              <section key={index} className="contents">
                {chapter.title && <h2>{chapter.title}</h2>}
                <ol>
                  {chapter.sections.map((s) => (
                    <li key={s.n} className={s.state === "repealed" ? "contents__gone" : undefined}>
                      <Link to={`/library/${data.code}/${s.n}`} aria-label={`${word} ${s.n}, ${s.title}`}>
                        <span className="contents__number">{s.n}</span>
                        <span>{s.title}</span>
                      </Link>
                    </li>
                  ))}
                </ol>
              </section>
            ))
          )}
        </>
      )}
    </main>
  );
}
