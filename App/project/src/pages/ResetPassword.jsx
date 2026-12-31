import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { supabase } from "../lib/supabase";
import { MIN_PASSWORD } from "./Signup";

// Where the link in Supabase's recovery email lands. The link itself signs the
// person in with a temporary session.
export default function ResetPassword() {
  const { user, ready } = useAuth();
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    const { error: problem } = await supabase.auth.updateUser({ password });
    setBusy(false);
    if (problem) setError(problem.message);
    else navigate("/ask");
  };

  return (
    <main id="main" className="page page--narrow">
      <h1>Set a new password</h1>
      {ready && !user ? (
        <p>
          This reset link has expired or was already used. <Link to="/login">Ask for a new one from the log-in page</Link>.
        </p>
      ) : (
        <form className="form" onSubmit={submit}>
          <label>
            New password
            <input type="password" autoComplete="new-password" minLength={MIN_PASSWORD} required value={password} onChange={(e) => setPassword(e.target.value)} />
            <small>At least {MIN_PASSWORD} characters.</small>
          </label>
          {error && (
            <p className="form__error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="button" disabled={busy || !ready}>
            {busy ? "Saving…" : "Save password"}
          </button>
        </form>
      )}
    </main>
  );
}
