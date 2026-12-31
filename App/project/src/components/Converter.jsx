import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { convert } from "../lib/convert";

// Enough to draw the opening state before the full tables arrive.
const OPENING = {
  codes: { IPC: { short: "IPC", new: "BNS", newShort: "BNS", sections: { 420: { t: "Cheating and dishonestly inducing delivery of property", to: [["318(4)", "318", "Cheating"]] } } } },
  offences: { "318(4)": [["Cognizable", "Non-bailable", "Magistrate of the first class", "Imprisonment for 7 years and fine"]] },
};

const CODES = [
  ["IPC", "IPC"],
  ["CRPC", "CrPC"],
  ["IEA", "Evidence Act"],
];
const EXAMPLES = [
  ["IPC", "302"],
  ["IPC", "498A"],
  ["CRPC", "154"],
  ["CRPC", "438"],
  ["IEA", "65B"],
  ["IPC", "377"],
];

const describe = ({ offence }) => {
  if (!offence) return null;
  const parts = [];
  if (offence.punishment) parts.push(`Punishment: ${offence.punishment.charAt(0).toLowerCase()}${offence.punishment.slice(1)}.`);
  if (/^cognizable/i.test(offence.cognizable)) parts.push("Police can arrest without a warrant.");
  else if (/^non-cognizable/i.test(offence.cognizable)) parts.push("Police need a magistrate's order to investigate.");
  if (/^non-bailable/i.test(offence.bailable)) parts.push("Bail is up to the court.");
  else if (/^bailable/i.test(offence.bailable)) parts.push("Bail is a right.");
  return parts.join(" ");
};

export default function Converter() {
  const [tables, setTables] = useState(OPENING);
  const [code, setCode] = useState("IPC");
  const [number, setNumber] = useState("420");

  useEffect(() => {
    let live = true;
    import("../data/converter.json").then((module) => live && setTables(module.default));
    return () => {
      live = false;
    };
  }, []);

  const result = useMemo(() => convert(tables, code, number), [tables, code, number]);
  const [first, ...others] = result?.to ?? [];
  const pick = (nextCode, nextNumber) => {
    setCode(nextCode);
    setNumber(nextNumber);
  };

  return (
    <div className="converter">
      <h1 className="converter__line">
        <span className="converter__side">
          <label className="converter__code">
            <span className="visually-hidden">Old code</span>
            <select value={code} onChange={(event) => setCode(event.target.value)}>
              {CODES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="visually-hidden">Old section number</span>
            <input
              className="converter__number converter__number--old"
              value={number}
              inputMode="text"
              autoComplete="off"
              spellCheck="false"
              maxLength={5}
              onChange={(event) => setNumber(event.target.value)}
              onFocus={(event) => event.target.select()}
            />
          </label>
        </span>
        <span className="converter__is">{first ? "is now" : result ? "was" : ""}</span>
        <span className="converter__side" aria-live="polite">
          <span className="converter__code">{first ? result.newShort : "\u00a0"}</span>
          <span key={first?.n ?? "none"} className={`converter__number converter__number--new${first ? "" : " converter__number--gone"}`}>
            {first ? first.n : result ? "dropped" : "?"}
          </span>
        </span>
      </h1>
      <div className="converter__detail">
        {result ? (
          <>
            <p>
              <strong>{first?.title || result.old.title}.</strong> {describe(result)} {result.note}
              {others.length > 0 && ` See also ${others.slice(0, 3).map((o) => o.n).join(", ")}.`}{" "}
              {first && <Link to={`/library/${result.newCode}/${first.section}`}>Read section {first.section}</Link>}
            </p>
          </>
        ) : (
          <p>{number.trim() ? `The ${CODES.find(([c]) => c === code)[1]} had no section ${number.trim()}.` : "Type an old section number."}</p>
        )}
        <p className="converter__try">
          Try{" "}
          {EXAMPLES.map(([c, n]) => (
            <button key={c + n} type="button" onClick={() => pick(c, n)} aria-pressed={c === code && n === number}>
              {CODES.find(([value]) => value === c)[1]} {n}
            </button>
          ))}
        </p>
      </div>
    </div>
  );
}
