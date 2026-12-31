import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { Menu, X } from "lucide-react";
import { useAuth } from "../lib/auth";
import { supabase } from "../lib/supabase";

const LINKS = [
  ["/ask", "Ask"],
  ["/library", "Library"],
  ["/changes", "What changed"],
  ["/about", "About"],
];

export default function Header({ onCloth }) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);

  return (
    <header className={`header${onCloth ? " header--cloth" : ""}${open ? " header--open" : ""}`}>
      <Link to="/" className="wordmark" aria-label="LawPal home">
        <span className="wordmark__rule" aria-hidden="true" />
        LawPal
      </Link>
      <button type="button" className="header__toggle" aria-expanded={open} aria-controls="site-nav" onClick={() => setOpen(!open)}>
        {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
        {open ? "Close" : "Menu"}
      </button>
      <nav id="site-nav" className="header__nav" aria-label="Main">
        {LINKS.map(([to, label]) => (
          <NavLink key={to} to={to}>
            {label}
          </NavLink>
        ))}
        {supabase && (
          <span className="header__account">
            {user ? (
              <button type="button" className="button button--quiet" onClick={() => supabase.auth.signOut()}>
                Log out
              </button>
            ) : (
              <>
                <NavLink to="/login">Log in</NavLink>
                <Link to="/signup" className="button button--quiet">
                  Create account
                </Link>
              </>
            )}
          </span>
        )}
      </nav>
    </header>
  );
}
