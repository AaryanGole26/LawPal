import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { supabase } from "../lib/supabase";

export default function Login() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [mode, setMode] = useState("password");
  const [codeSent, setCodeSent] = useState(false);
  const [form, setForm] = useState({ email: "", password: "", code: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const set = (event) => setForm({ ...form, [event.target.name]: event.target.value });

  if (!supabase) return <Navigate to="/ask" replace />;
  if (user) return <Navigate to="/ask" replace />;

  const run = async (action) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const { error: problem } = await action();
      if (problem) throw problem;
      return true;
    } catch (problem) {
      setError(problem.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const email = form.email.trim();
  const submit = async (event) => {
    event.preventDefault();
    if (mode === "password") {
      if (await run(() => supabase.auth.signInWithPassword({ email, password: form.password }))) navigate("/ask");
    } else if (!codeSent) {
      const sent = await run(() => supabase.auth.signInWithOtp({ email, options: { shouldCreateUser: false, emailRedirectTo: window.location.origin } }));
      if (sent) {
        setCodeSent(true);
        setNotice(`We emailed a sign-in message to ${email}. Use its link, or type its code here.`);
      }
    } else if (await run(() => supabase.auth.verifyOtp({ email, token: form.code.trim(), type: "email" }))) navigate("/ask");
  };

  const forgot = async () => {
    if (!email) {
      setError("Type your email first, then choose “Forgot password”.");
      return;
    }
    if (await run(() => supabase.auth.resetPasswordForEmail(email, { redirectTo: `${window.location.origin}/reset-password` })))
      setNotice("If that email has an account, a reset link is on its way.");
  };

  const switchMode = () => {
    setMode(mode === "password" ? "code" : "password");
    setCodeSent(false);
    setError("");
    setNotice("");
  };

  return (
    <main id="main" className="page page--narrow">
      <h1>Log in</h1>
      <p className="lead">An account keeps your chats across devices and lets LawPal check live court records for you.</p>
      <form className="form" onSubmit={submit}>
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required value={form.email} onChange={set} readOnly={codeSent} />
        </label>
        {mode === "password" && (
          <label>
            Password
            <input name="password" type="password" autoComplete="current-password" required value={form.password} onChange={set} />
          </label>
        )}
        {codeSent && (
          <label>
            Code from the email
            <input name="code" inputMode="numeric" autoComplete="one-time-code" required value={form.code} onChange={set} />
          </label>
        )}
        {error && (
          <p className="form__error" role="alert">
            {error}
          </p>
        )}
        {notice && <p role="status">{notice}</p>}
        <button type="submit" className="button" disabled={busy}>
          {mode === "password" || codeSent ? "Log in" : "Email me a code"}
        </button>
        <p className="form__links">
          <button type="button" className="link" onClick={switchMode}>
            {mode === "password" ? "Log in with an email code" : "Log in with a password"}
          </button>
          {mode === "password" && (
            <button type="button" className="link" onClick={forgot} disabled={busy}>
              Forgot password
            </button>
          )}
        </p>
      </form>
      <p>
        No account? <Link to="/signup">Create one</Link>
      </p>
    </main>
  );
}
