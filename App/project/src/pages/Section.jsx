import { Link, useNavigate, useParams } from "react-router-dom";
import LoadState from "../components/LoadState";
import { LawText, Notices, Stamp } from "../components/Law";
import { useApi } from "../lib/useApi";

export default function Section() {
  const { act, number } = useParams();
  const navigate = useNavigate();
  const { data, ...state } = useApi(`/library/${encodeURIComponent(act)}/${encodeURIComponent(number)}`);

  return (
    <main id="main" className="page page--reading">
      <p className="crumbs">
        <Link to="/library">Library</Link> / <Link to={`/library/${act}`}>{data?.actName ?? act}</Link>
      </p>
      <LoadState {...state} what="the section" />
      {data && (
        <>
          <h1 className="section-title">
            <span className="section-title__number">{data.n}</span>
            <span>
              {data.title} <Stamp status={data.status} />
            </span>
          </h1>
          {data.status !== "in force" && <p>{data.statusLine}</p>}
          {data.replacedBy.length > 0 && (
            <p>
              Now covered by{" "}
              {data.replacedBy.map((r, i) => (
                <span key={r.n + i}>
                  {i > 0 && ", "}
                  <Link to={`/library/${r.act}/${r.n}`}>
                    {r.short} {r.n}
                  </Link>
                </span>
              ))}
              .
            </p>
          )}
          <Notices notices={data.notices} />

          {data.state === "missing" ? (
            <p>
              The text of this section is missing from LawPal's copy. Read it on{" "}
              <a href="https://www.indiacode.nic.in/" target="_blank" rel="noopener noreferrer">
                India Code
              </a>
              .
            </p>
          ) : (
            <LawText text={data.text} />
          )}

          {data.offences.length > 0 && (
            <div className="table-wrap">
              <table>
                <caption>How the offence is treated (BNSS, First Schedule)</caption>
                <thead>
                  <tr>
                    <th scope="col">Provision</th>
                    <th scope="col">Punishment</th>
                    <th scope="col">Arrest without warrant</th>
                    <th scope="col">Bail</th>
                    <th scope="col">Tried by</th>
                  </tr>
                </thead>
                <tbody>
                  {data.offences.map((o, i) => (
                    <tr key={i}>
                      <th scope="row">{o.provision}</th>
                      <td>{o.punishment}</td>
                      <td>{o.cognizable}</td>
                      <td>{o.bailable}</td>
                      <td>{o.triable_by}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p>
            <button
              type="button"
              className="button"
              onClick={() => navigate("/ask", { state: { question: `Explain ${data.kind.toLowerCase()} ${data.n} of the ${data.actName} in plain words.` } })}
            >
              Explain this in plain words
            </button>
          </p>
          <nav className="pager" aria-label="Neighbouring sections">
            {data.previous ? (
              <Link to={`/library/${data.act}/${data.previous.n}`} rel="prev">
                <small>Previous</small>
                {data.previous.n}. {data.previous.title}
              </Link>
            ) : (
              <span />
            )}
            {data.next && (
              <Link to={`/library/${data.act}/${data.next.n}`} rel="next">
                <small>Next</small>
                {data.next.n}. {data.next.title}
              </Link>
            )}
          </nav>
        </>
      )}
    </main>
  );
}
