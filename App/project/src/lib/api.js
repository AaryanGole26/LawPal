import { supabase } from "./supabase";

const baseUrl = () => {
  const raw = (import.meta.env.VITE_API_URL || "").trim();
  if (!raw) return "http://127.0.0.1:5050";
  return (/^https?:\/\//i.test(raw) ? raw : `https://${raw}`).replace(/\/+$/, "");
};

export const API_BASE_URL = baseUrl();
const GUEST_ID_KEY = "lawpal-guest-id";

// Only used to rate-limit guests separately when they share an IP address.
const guestId = () => {
  try {
    let id = sessionStorage.getItem(GUEST_ID_KEY);
    if (!id) {
      id = crypto.randomUUID();
      sessionStorage.setItem(GUEST_ID_KEY, id);
    }
    return id;
  } catch {
    return crypto.randomUUID();
  }
};

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const OFFLINE = "LawPal's server is not responding. Check your connection and try again.";

const identityHeaders = async () => {
  try {
    const { data } = (await supabase?.auth.getSession()) ?? {};
    if (data?.session) return { Authorization: `Bearer ${data.session.access_token}` };
  } catch {
    // Fall through: an unreadable session is a guest.
  }
  return { "X-Guest-ID": guestId() };
};

const send = async (path, { method = "GET", body, signal } = {}) => {
  const headers = await identityHeaders();
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError(OFFLINE, 0, "NETWORK_ERROR");
  }
  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      // A proxy in front of the backend may answer with an HTML page.
    }
    throw new ApiError(data?.error || `The server returned an error (${response.status}).`, response.status, data?.code);
  }
  return response;
};

export const apiFetch = async (path, options) => {
  const response = await send(path, options);
  try {
    return await response.json();
  } catch {
    throw new ApiError("The server sent an unreadable response. Please try again.", response.status, "BAD_RESPONSE");
  }
};

/** Splits server-sent events out of a text buffer. Returns [events, unfinished remainder]. */
export const parseEvents = (buffer) => {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop();
  const events = [];
  for (const block of blocks) {
    let event = "message";
    const data = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length) events.push({ event, data: JSON.parse(data.join("\n")) });
  }
  return [events, rest];
};

/**
 * Asks a question. Calls onSources and onText as the answer arrives and resolves
 * with the complete result, which replaces whatever was shown while streaming.
 */
export const askQuestion = async ({ query, history, mode, signal, onSources, onText }) => {
  const response = await send("/chat", { method: "POST", signal, body: { query, history, mode, stream: true } });
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  for (;;) {
    let chunk;
    try {
      chunk = await reader.read();
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new ApiError("The connection dropped before the answer finished. Please try again.", 0, "NETWORK_ERROR");
    }
    buffer += decoder.decode(chunk.value ?? new Uint8Array(), { stream: !chunk.done });
    const [events, rest] = parseEvents(chunk.done ? `${buffer}\n\n` : buffer);
    buffer = rest;
    for (const { event, data } of events) {
      if (event === "sources") onSources?.(data);
      else if (event === "delta") {
        text += data.text;
        onText?.(text);
      } else if (event === "done") return data;
      else if (event === "error") throw new ApiError(data.error, 502, data.code);
    }
    if (chunk.done) throw new ApiError("The answer was cut off. Please try again.", 0, "INCOMPLETE");
  }
};
