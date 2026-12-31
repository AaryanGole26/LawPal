import { formatDate } from "../lib/text";

const LEVELS = [/^\((?:\d{1,3}[A-Z]?)\)/, /^\((?:[a-z]{1,2})\)/];

/** Statute text, one paragraph per sub-section or clause, indented as in a bare Act. */
export const LawText = ({ text }) => (
  <div className="law">
    {text.split("\n").map((paragraph, index) => {
      const level = LEVELS[0].test(paragraph) ? 0 : LEVELS[1].test(paragraph) ? 1 : 0;
      return (
        <p key={index} className={level ? "law__clause" : undefined}>
          {paragraph}
        </p>
      );
    })}
  </div>
);

export const Stamp = ({ status }) => (status === "repealed" ? <span className="stamp">Repealed</span> : null);

export const Notices = ({ notices }) =>
  notices?.length ? (
    <ul className="notices">
      {notices.map((notice) => (
        <li key={notice.id}>
          {notice.note} {notice.auto && !notice.textOnly && "Found automatically and not checked by a person. "}
          <a href={notice.source.url} target="_blank" rel="noopener noreferrer">
            {notice.source.label}
          </a>
          {notice.date.length === 10 && `, ${formatDate(notice.date)}`}
        </li>
      ))}
    </ul>
  ) : null;
