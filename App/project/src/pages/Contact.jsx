import { useState } from "react";
import { apiFetch } from "../lib/api";

const EMPTY = { firstName: "", lastName: "", email: "", subject: "", message: "" };

export default function Contact() {
  const [form, setForm] = useState(EMPTY);
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState("");
  const set = (event) => setForm({ ...form, [event.target.name]: event.target.value });

  const submit = async (event) => {
    event.preventDefault();
    setStatus("sending");
    setError("");
    try {
      await apiFetch("/submit-form", { method: "POST", body: form });
      setForm(EMPTY);
      setStatus("sent");
    } catch (problem) {
      setError(problem.message);
      setStatus("idle");
    }
  };

  return (
    <main id="main" className="page page--narrow">
      <h1>Contact</h1>
      <p className="lead">Found a wrong answer, a missing Act or something broken? Tell us. We cannot take on cases or give legal advice by email.</p>
      {status === "sent" ? (
        <p className="form__done" role="status">
          Message sent. <button type="button" className="link" onClick={() => setStatus("idle")}>Send another</button>
        </p>
      ) : (
        <form className="form" onSubmit={submit}>
          <div className="form__pair">
            <label>
              First name
              <input name="firstName" autoComplete="given-name" maxLength={100} required value={form.firstName} onChange={set} />
            </label>
            <label>
              Last name
              <input name="lastName" autoComplete="family-name" maxLength={100} required value={form.lastName} onChange={set} />
            </label>
          </div>
          <label>
            Email
            <input name="email" type="email" autoComplete="email" maxLength={254} required value={form.email} onChange={set} />
          </label>
          <label>
            What is it about?
            <select name="subject" required value={form.subject} onChange={set}>
              <option value="" disabled>
                Choose one
              </option>
              <option>A wrong or outdated answer</option>
              <option>A missing law</option>
              <option>Something broken</option>
              <option>Something else</option>
            </select>
          </label>
          <label>
            Message
            <textarea name="message" rows={6} maxLength={5000} required value={form.message} onChange={set} />
          </label>
          {error && (
            <p className="form__error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="button" disabled={status === "sending"}>
            {status === "sending" ? "Sending…" : "Send message"}
          </button>
        </form>
      )}
    </main>
  );
}
