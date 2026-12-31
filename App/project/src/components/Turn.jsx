import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, Phone, RotateCcw, Square, Volume2 } from "lucide-react";
import { LawText, Notices, Stamp } from "./Law";
import { voiceLanguage } from "./AskBox";
import { linkCitations, speechLanguage, toSpeech } from "../lib/text";

const citedIn = (text) => new Set([...text.matchAll(/\[(\d{1,2})\]/g)].map((m) => Number(m[1])));

/** Reads one answer aloud. Starting another stops the first. */
const useReadAloud = () => {
  const [speaking, setSpeaking] = useState(false);
  const supported = typeof window !== "undefined" && "speechSynthesis" in window;
  const mine = useRef(null);

  useEffect(
    () => () => {
      if (mine.current) window.speechSynthesis.cancel();
    },
    []
  );

  const toggle = (markdown) => {
    window.speechSynthesis.cancel();
    if (speaking) return;
    const words = toSpeech(markdown);
    const utterance = new SpeechSynthesisUtterance(words);
    utterance.lang = speechLanguage(words, voiceLanguage());
    utterance.onend = utterance.onerror = () => {
      mine.current = null;
      setSpeaking(false);
    };
    mine.current = utterance;
    setSpeaking(true);
    window.speechSynthesis.speak(utterance);
  };
  return { supported, speaking, toggle };
};

const Note = ({ id, number, source, open, active, onToggle }) => (
  <li id={id} className={`note${open ? " note--open" : ""}${active ? " note--active" : ""}`} tabIndex={-1}>
    <button type="button" className="note__head" aria-expanded={open} onClick={onToggle}>
      <span className="note__number">{number}</span>
      <span>
        <b>
          {source.short} {source.n}
        </b>{" "}
        {source.title} <Stamp status={source.status} />
      </span>
    </button>
    <Notices notices={source.notices} />
    <div className="note__text">
      <LawText text={source.text} />
    </div>
    <Link to={`/library/${source.act}/${source.n}`}>
      Read the full {source.kind.toLowerCase()}
    </Link>
  </li>
);

const HelpNumbers = ({ items }) => (
  <ul className="help">
    {items.map((h) => (
      <li key={h.id}>
        {h.phone ? (
          <a className="help__phone" href={`tel:${h.phone}`}>
            <Phone size={15} aria-hidden="true" /> {h.phone}
          </a>
        ) : (
          <a className="help__phone" href={h.url} target="_blank" rel="noopener noreferrer">
            Open
          </a>
        )}{" "}
        {h.phone && h.url ? (
          <a href={h.url} target="_blank" rel="noopener noreferrer">
            {h.name}
          </a>
        ) : (
          h.name
        )}
      </li>
    ))}
  </ul>
);

const CourtRecords = ({ cases = [], judgments = [] }) =>
  cases.length + judgments.length ? (
    <ul className="records">
      {cases.map((c) => (
        <li key={c.cnr}>
          <a href={c.url} target="_blank" rel="noopener noreferrer">
            {c.title}
          </a>
          <p>
            {[c.court, c.status && `Status: ${c.status.toLowerCase()}`, c.decisionDate && `Decided ${c.decisionDate}`, c.nextHearingDate && `Next hearing ${c.nextHearingDate}`]
              .filter(Boolean)
              .join(". ")}
            . From eCourts, CNR {c.cnr}.
          </p>
        </li>
      ))}
      {judgments.map((j) => (
        <li key={j.id}>
          <a href={j.url} target="_blank" rel="noopener noreferrer">
            {j.title}
          </a>
          <p>
            {j.court}
            {j.date && `, ${j.date}`}. Found on Indian Kanoon.
          </p>
        </li>
      ))}
    </ul>
  ) : null;

const reading = (sources) => {
  if (!sources?.length) return "Finding the law that applies…";
  const names = sources.slice(0, 3).map((s) => `${s.short} ${s.n}`);
  return `Reading ${names.join(", ")}${sources.length > 3 ? ` and ${sources.length - 3} more` : ""}…`;
};

function Turn({ id, question, answer, isLast, onAsk, onRetry, onMove }) {
  const [active, setActive] = useState(null);
  const [opened, setOpened] = useState(() => new Set());
  const [copied, setCopied] = useState(false);
  const voice = useReadAloud();
  const { content = "", pending, error, sources = [], notice } = answer ?? {};

  const cited = useMemo(() => citedIn(content), [content]);
  const notes = sources.map((source, i) => ({ source, number: i + 1 }));
  const shown = notes.filter((n) => cited.has(n.number));
  const rest = notes.filter((n) => !cited.has(n.number));

  const toggle = (number) => {
    const next = new Set(opened);
    if (!next.delete(number)) next.add(number);
    setOpened(next);
  };

  const openSource = (number) => {
    setActive(number);
    setOpened(new Set(opened).add(number));
    requestAnimationFrame(() => {
      const note = document.getElementById(`${id}-source-${number}`);
      note?.scrollIntoView({ block: "nearest", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      note?.focus({ preventScroll: true });
    });
  };

  const components = {
    a: ({ href = "", children }) => {
      const source = /^#source-(\d+)$/.exec(href);
      if (!source)
        return (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {children}
          </a>
        );
      const number = Number(source[1]);
      const s = sources[number - 1];
      return (
        // A link, not a button: links flow with the text, so the mark stays on its word.
        <a
          className="cite"
          href={`#${id}-source-${number}`}
          aria-label={`Source ${number}: ${s.short} ${s.n}, ${s.title}`}
          onClick={(event) => {
            event.preventDefault();
            openSource(number);
          }}
        >
          {number}
        </a>
      );
    },
    // The law comes from the sources, never from a picture the model links to.
    img: () => null,
  };

  const copy = async () => {
    const list = shown.map(({ number, source }) => `[${number}] ${source.actName}, ${source.kind.toLowerCase()} ${source.n}: ${source.title}`);
    try {
      await navigator.clipboard.writeText([content, list.length ? `\nSources\n${list.join("\n")}` : ""].join("\n").trim());
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // The browser refused. The text can still be selected by hand.
    }
  };

  const noteList = (items) =>
    items.map(({ number, source }) => (
      <Note
        key={number}
        id={`${id}-source-${number}`}
        number={number}
        source={source}
        open={opened.has(number)}
        active={active === number}
        onToggle={() => toggle(number)}
      />
    ));

  return (
    <article className="turn">
      <div className="turn__main">
        <h2 className="turn__question">{question}</h2>
        {answer?.urgent && answer.help?.length > 0 && (
          <div className="urgent">
            <p>If you are in danger, call now.</p>
            <HelpNumbers items={answer.help} />
          </div>
        )}
        {content && (
          <div className="answer">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
              {linkCitations(content, sources.length)}
            </ReactMarkdown>
          </div>
        )}
        {pending && !content && (
          <p className="turn__status" role="status">
            {reading(sources)}
          </p>
        )}
        {error && (
          <div className="turn__error" role="alert">
            <p>{error}</p>
            <button type="button" className="button button--quiet" onClick={onRetry}>
              <RotateCcw size={15} aria-hidden="true" /> Try again
            </button>
          </div>
        )}
        {notice && <p className="turn__notice">{notice}</p>}
        <CourtRecords cases={answer?.cases} judgments={answer?.judgments} />
        {!answer?.urgent && answer?.help?.length > 0 && <HelpNumbers items={answer.help} />}

        {!pending && content && !error && (
          <div className="turn__actions">
            <button type="button" className="icon-button" onClick={copy}>
              {copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
            {voice.supported && (
              <button type="button" className="icon-button" onClick={() => voice.toggle(content)}>
                {voice.speaking ? <Square size={16} aria-hidden="true" /> : <Volume2 size={16} aria-hidden="true" />}
                <span>{voice.speaking ? "Stop reading" : "Read aloud"}</span>
              </button>
            )}
          </div>
        )}
        {isLast && !pending && answer?.betterMode && (
          <p className="turn__move">
            This looks like a question for the {answer.betterMode.label} chat, which knows what to ask you about it.{" "}
            <button type="button" className="link" onClick={() => onMove(question, answer.betterMode.id)}>
              Ask it there
            </button>
          </p>
        )}
        {isLast && !pending && answer?.followUps?.length > 0 && (
          <div className="next">
            <h3>Ask next</h3>
            <ul>
              {answer.followUps.map((f) => (
                <li key={f.q}>
                  <button type="button" onClick={() => onAsk(f.q)}>
                    {f.q}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {!error && (shown.length > 0 || (!pending && rest.length > 0) || answer?.alsoMentioned?.length > 0) && (
        <aside className="turn__margin" aria-label="Sources">
          {shown.length > 0 && <ol>{noteList(shown)}</ol>}
          {answer?.alsoMentioned?.length > 0 && (
            <p className="turn__also">
              Also mentioned:{" "}
              {answer.alsoMentioned.map((m, i) => (
                <span key={m.act + m.n}>
                  {i > 0 && ", "}
                  <Link to={`/library/${m.act}/${m.n}`} title={m.title}>
                    {m.short} {m.n}
                  </Link>
                </span>
              ))}
            </p>
          )}
          {!pending && rest.length > 0 && (
            <details className="turn__rest">
              <summary>
                {rest.length} {shown.length > 0 && "more "}
                {rest.length === 1 ? "section" : "sections"} read, not cited
              </summary>
              <ol>{noteList(rest)}</ol>
            </details>
          )}
        </aside>
      )}
    </article>
  );
}

export default memo(Turn);
