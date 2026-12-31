import { Link } from "react-router-dom";
import corpus from "../data/corpus.json";
import { formatDate } from "../lib/text";
import { useLaw } from "../lib/useLaw";

const HELP = ["emergency", "legal_aid", "women", "child", "cyber", "consumer", "elder"].map((id) => corpus.help[id]);

export default function Footer() {
  const { refreshed, checked } = useLaw();
  return (
    <footer className="footer">
      <section aria-labelledby="footer-help">
        <h2 id="footer-help">Numbers to call</h2>
        <ul className="footer__help">
          {HELP.map((h) => (
            <li key={h.phone}>
              <a href={`tel:${h.phone}`}>{h.phone}</a> {h.name}
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="footer-links">
        <h2 id="footer-links">LawPal</h2>
        <ul>
          <li>
            <Link to="/library">Library</Link>
          </li>
          <li>
            <Link to="/changes">What changed</Link>
          </li>
          <li>
            <Link to="/about">About</Link>
          </li>
          <li>
            <Link to="/contact">Contact</Link>
          </li>
          <li>
            <a href="https://github.com/AaryanGole26/LawPal">Source code</a>
          </li>
        </ul>
      </section>
      <p className="footer__note">
        LawPal explains the law. It is not a lawyer and is not run by the government. Before you act on something important, read the section it cites and
        speak to an advocate. Statute text last changed {formatDate(refreshed)}
        {checked && `, last checked ${formatDate(checked.slice(0, 10))}`}.
      </p>
    </footer>
  );
}
