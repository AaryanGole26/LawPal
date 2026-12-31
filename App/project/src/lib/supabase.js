import { createClient } from "@supabase/supabase-js";

const url = (import.meta.env.VITE_SUPABASE_URL || "").trim().replace(/\/+$/, "");
const key = (import.meta.env.VITE_SUPABASE_ANON_KEY || "").trim();

/** Null when Supabase is not set up. The site then works for guests, without accounts. */
export const supabase = url && key ? createClient(url, key) : null;
