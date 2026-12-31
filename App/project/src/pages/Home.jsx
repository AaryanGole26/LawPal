import { Link, useNavigate } from "react-router-dom";
import AskBox from "../components/AskBox";
import Converter from "../components/Converter";
import topics from "../data/topics.json";
import { askPath, modes } from "../lib/modes";
import { formatDate } from "../lib/text";
import { useLaw } from "../lib/useLaw";

export default function Home() {
  const navigate = useNavigate();
  const { changes } = useLaw();
  const ask = (question, mode) => navigate(askPath(mode), { state: { question } });

  return (
    <main id="main">
      <section className="hero">
        <Converter />
        <div className="hero__ask">
          <p>
            India replaced its criminal codes in July 2024, its labour laws in 2025 and its Income-tax Act in 2026. LawPal answers from the law as it stands now
            and shows you the section behind every answer.
          </p>
          <AskBox onAsk={(question) => ask(question)} label="What happened?" placeholder="What happened? Write in English, हिन्दी or your own language." />
        </div>
      </section>

      <section id="problems" className="index" aria-labelledby="index-title">
        <h2 id="index-title">Start with your problem</h2>
        <p className="index__intro">Each of these opens a chat set up for that kind of problem. It knows which Acts to look in first and what to ask you.</p>
        <div className="index__modes">
          {modes
            .filter((mode) => mode.groups.length)
            .map((mode) => (
              <div key={mode.id} className="index__mode">
                <h3>
                  <Link to={askPath(mode.id)}>{mode.label}</Link>
                </h3>
                <p>{mode.blurb}</p>
                {mode.groups.map((group) => (
                  <div key={group}>
                    <h4>{group}</h4>
                    <ul>
                      {topics
                        .filter((topic) => topic.group === group)
                        .map((topic) => (
                          <li key={topic.id}>
                            <button type="button" onClick={() => ask(topic.starter, mode.id)} title={topic.starter}>
                              {topic.label}
                            </button>
                          </li>
                        ))}
                    </ul>
                  </div>
                ))}
              </div>
            ))}
        </div>
      </section>

      <section className="specimen" aria-labelledby="specimen-title">
        <h2 id="specimen-title">Every claim has its section beside it</h2>
        <p className="specimen__intro">Bare Acts are printed with notes in the margin. LawPal's answers work the same way, so you can check them, or hand them to someone who can.</p>
        <figure className="specimen__sheet">
          <div className="specimen__answer">
            <p className="specimen__question">A cheque I was given bounced. How fast do I have to act?</p>
            <p>
              Send the person who gave it a written demand within 30 days of the bank telling you it bounced<sup>1</sup>. If they do not pay within 15 days of
              getting it, you can file a complaint<sup>1</sup>, and you have one month from then to do it<sup>2</sup>.
            </p>
            <p>Keep the cheque, the bank's return memo and proof that the notice was delivered.</p>
          </div>
          <div className="specimen__margin">
            <div className="note">
              <p className="note__head">
                <span className="note__number">1</span>
                <span>
                  <b>NI Act 138</b> Dishonour of cheque
                </span>
              </p>
              <p className="law">
                “…makes a demand for the payment of the said amount of money by giving a notice in writing, to the drawer of the cheque, within thirty days of the
                receipt of information by him from the bank…”
              </p>
              <Link to="/library/NIA/138">Read section 138</Link>
            </div>
            <div className="note">
              <p className="note__head">
                <span className="note__number">2</span>
                <span>
                  <b>NI Act 142</b> Cognizance of offences
                </span>
              </p>
              <Link to="/library/NIA/142">Read section 142</Link>
            </div>
          </div>
          <figcaption>An example answer. Yours will depend on your facts.</figcaption>
        </figure>
      </section>

      <section className="recent" aria-labelledby="recent-title">
        <h2 id="recent-title">What changed recently</h2>
        <ol className="recent__list">
          {changes
            .filter((u) => u.date.length === 10)
            .slice(0, 4)
            .map((u) => (
              <li key={u.id}>
                <time dateTime={u.date}>{formatDate(u.date)}</time>
                <Link to={`/changes#${u.id}`}>{u.title}</Link>
                {u.auto && <span>Reported, not checked</span>}
              </li>
            ))}
        </ol>
        <Link to="/changes">See every change LawPal tracks</Link>
      </section>
    </main>
  );
}
