import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { formatDate } from "../lib/text";
import { useLaw } from "../lib/useLaw";

const STATUS = { "in force": "In force", phased: "Starting in phases", "not in force": "Not in force", "check commencement": "Start date not confirmed", reported: "Reported, not checked" };

export default function Changes() {
  const { hash } = useLocation();
  const { changes, newsChecked } = useLaw();
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash, changes]);

  return (
    <main id="main" className="page page--reading">
      <h1>What changed</h1>
      <p className="lead">
        Changes in central law that LawPal takes into account. When one affects a section, the answer says so and the section carries a note. The list is
        not complete.
      </p>
      {newsChecked && (
        <p>
          LawPal also searches official sites for new ones, last on {formatDate(newsChecked.slice(0, 10))}. What it finds is marked “Reported, not checked”,
          because no person has read it yet.
        </p>
      )}
      <ol className="changes">
        {changes.map((u) => (
          <li key={u.id} id={u.id}>
            <p className="changes__when">
              <time dateTime={u.date}>{formatDate(u.date)}</time>
              <span>{STATUS[u.status]}</span>
            </p>
            <div>
              <h2>{u.title}</h2>
              <p>{u.summary}</p>
              <p className="changes__links">
                {u.affects.flatMap((a) =>
                  a.sections.length
                    ? a.sections.map((n) => (
                        <Link key={a.act + n} to={`/library/${a.act}/${n}`}>
                          {a.short} {n}
                        </Link>
                      ))
                    : [
                        <Link key={a.act} to={`/library/${a.act}`}>
                          {a.short}
                        </Link>,
                      ]
                )}
                <a href={u.source.url} target="_blank" rel="noopener noreferrer">
                  Source: {u.source.label}
                </a>
              </p>
            </div>
          </li>
        ))}
      </ol>
    </main>
  );
}
