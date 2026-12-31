import { supabase } from "./supabase";

/*
 * Where conversations live. Guests: this browser only. Signed-in users: the
 * `chats` table in Supabase, where row-level security limits each person to
 * their own rows. The LawPal server never stores them.
 */
const LOCAL_KEY = "lawpal-chats";
const MAX_LOCAL_CHATS = 30;
const EXCERPT_CHARS = 700;

/** Drops what can be fetched again, so a long chat stays small. */
export const compact = (messages) =>
  messages
    .filter((m) => !m.pending && !m.error)
    .map((m) => ({
      ...m,
      sources: m.sources?.map((s) => ({
        ...s,
        text: s.text.length > EXCERPT_CHARS ? `${s.text.slice(0, EXCERPT_CHARS)}…` : s.text,
        trimmed: s.trimmed || s.text.length > EXCERPT_CHARS,
      })),
    }));

export const titleFrom = (question) => {
  const line = question.trim().replace(/\s+/g, " ");
  if (line.length <= 60) return line;
  return `${line.slice(0, 60).replace(/\s\S*$/, "")}…`;
};

const readLocal = () => {
  try {
    const chats = JSON.parse(localStorage.getItem(LOCAL_KEY));
    return Array.isArray(chats) ? chats : [];
  } catch {
    return [];
  }
};

const writeLocal = (chats) => {
  let keep = chats.slice(0, MAX_LOCAL_CHATS);
  while (keep.length) {
    try {
      localStorage.setItem(LOCAL_KEY, JSON.stringify(keep));
      return;
    } catch {
      // Storage is full: give up the oldest chats first.
      keep = keep.slice(0, -1);
    }
  }
  try {
    localStorage.removeItem(LOCAL_KEY);
  } catch {
    // Storage is blocked. The chat still works until the page closes.
  }
};

const localStore = {
  async list() {
    return readLocal();
  },
  async save(chat) {
    writeLocal([chat, ...readLocal().filter((c) => c.id !== chat.id)]);
  },
  async remove(id) {
    writeLocal(readLocal().filter((c) => c.id !== id));
  },
};

const accountStore = (userId) => {
  const check = ({ data, error }) => {
    if (error) throw new Error(error.message);
    return data;
  };
  return {
    async list() {
      const rows = check(await supabase.from("chats").select("id, title, messages, updated_at").order("updated_at", { ascending: false }).limit(100));
      return rows.map((r) => ({ id: r.id, title: r.title, messages: r.messages, updatedAt: r.updated_at }));
    },
    async save(chat) {
      check(await supabase.from("chats").upsert({ id: chat.id, user_id: userId, title: chat.title, messages: chat.messages, updated_at: chat.updatedAt }));
    },
    async remove(id) {
      check(await supabase.from("chats").delete().eq("id", id));
    },
  };
};

export const storeFor = (user) => (user && supabase ? accountStore(user.id) : localStore);

/** The person's latest questions, newest first, for suggesting what to ask next. */
export const recentQuestions = (chats, limit = 12) =>
  chats.flatMap((c) => c.messages.filter((m) => m.role === "user").map((m) => m.content).reverse()).slice(0, limit);
