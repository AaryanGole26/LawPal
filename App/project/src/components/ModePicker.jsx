import { modes } from "../lib/modes";

/** The kinds of chat, as the tabs on a set of case files. */
export default function ModePicker({ value, onChange, children }) {
  return (
    <div className="files">
      <fieldset className="files__tabs">
        <legend className="visually-hidden">What is it about?</legend>
        {modes.map((mode) => (
          <label key={mode.id} className="files__tab">
            <input type="radio" name="mode" value={mode.id} checked={mode.id === value} onChange={() => onChange(mode.id)} />
            <span>{mode.label}</span>
          </label>
        ))}
      </fieldset>
      <div className="files__sheet">{children}</div>
    </div>
  );
}
