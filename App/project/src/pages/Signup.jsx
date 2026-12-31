import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { supabase } from "../lib/supabase";

export const MIN_PASSWORD = 8;

export default function Signup() {
  const { user } = useAuth();
  const [form, setForm] = useState({ firstName: "", lastName: "", email: "", password: "" });
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState("");
  const set = (event) => setForm({ ...form, [event.target.name]: event.target.value });

  if (!supabase || user) return <Navigate to="/ask" replace />;

  const submit = async (event) => {
    event.preventDefault();
    setStatus("sending");
    setError("");
    try {
      const { error: problem } = await supabase.auth.signUp({
        email: form.email.trim(),
        password: form.password,
        options: { data: { first_name: form.firstName.trim(), last_name: form.lastName.trim() }, emailRedirectTo: window.location.origin },
      });
      if (problem) throw problem;
      setStatus("sent");
    } catch (problem) {
      setError(problem.message);
      setStatus("idle");
    }
  };

  if (status === "sent")
    return (
      <main id="main" className="page page--narrow">
        <h1>Check your email</h1>
        <p>We sent a link to {form.email}. Open it to finish creating your account.</p>
      </main>
    );

  return (
    <main id="main" className="page page--narrow">
      <h1>Create an account</h1>
      <p className="lead">It is free. You can also ask questions without one.</p>
      <form className="form" onSubmit={submit}>
        <div className="form__pair">
          <label>
            First name
            <input name="firstName" autoComplete="given-name" required value={form.firstName} onChange={set} />
          </label>
          <label>
            Last name
            <input name="lastName" autoComplete="family-name" required value={form.lastName} onChange={set} />
          </label>
        </div>
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required value={form.email} onChange={set} />
        </label>
        <label>
          Password
          <input name="password" type="password" autoComplete="new-password" minLength={MIN_PASSWORD} required value={form.password} onChange={set} />
          <small>At least {MIN_PASSWORD} characters.</small>
        </label>
        {error && (
          <p className="form__error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="button" disabled={status === "sending"}>
          {status === "sending" ? "Creating…" : "Create account"}
        </button>
      </form>
      <p>
        Have an account? <Link to="/login">Log in</Link>
      </p>
    </main>
  );
}
