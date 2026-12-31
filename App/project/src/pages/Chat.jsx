import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { PanelLeft, Plus, Trash2, X } from "lucide-react";
import AskBox from "../components/AskBox";
import ModePicker from "../components/ModePicker";
import Turn from "../components/Turn";
import { apiFetch, askQuestion } from "../lib/api";
import { useAuth } from "../lib/auth";
import { compact, recentQuestions, storeFor, titleFrom } from "../lib/chats";
import { askPath, fallbackOpeners, modeOf, modeOfChat, modes } from "../lib/modes";
import { supabase } from "../lib/supabase";

const HISTORY_SENT = 12;
const REASONS = { continue: "Pick up where you left off", related: "Related to what you asked", common: "Common questions" };

/** [user, bot, user, bot] to [{question, answer}]. */
const toTurns = (messages) =>
  messages.reduce((turns, message) => {
    if (message.role === "user") turns.push({ question: message.content, answer: null });
    else if (turns.length) turns[turns.length - 1].answer = message;
    return turns;
  }, []);

const forServer = (messages) =>
  messages
    .filter((m) => m.content && !m.error)
    .slice(-HISTORY_SENT)
    .map(({ role, content, followUps }) => ({ role, content, followUps }));

const Openers = ({ mode, recent, onAsk }) => {
  const [items, setItems] = useState(null);
  const key = JSON.stringify(recent);
  useEffect(() => {
    const controller = new AbortController();
    apiFetch("/suggestions", { method: "POST", body: { recent: JSON.parse(key), mode }, signal: controller.signal })
      .then((data) => setItems(data.suggestions?.length ? data.suggestions : fallbackOpeners(mode)))
      .catch((error) => error.name !== "AbortError" && setItems(fallbackOpeners(mode)));
    return () => controller.abort();
  }, [key, mode]);

  return (
    <div className="openers" aria-busy={!items}>
      {Object.entries(REASONS).map(([reason, heading]) => {
        const group = items?.filter((i) => i.reason === reason) ?? [];
        return group.length ? (
          <section key={reason}>
            <h2>{heading}</h2>
            <ul>
              {group.map((item) => (
                <li key={item.q}>
                  <button type="button" onClick={() => onAsk(item.q)}>
                    {item.q}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : null;
      })}
    </div>
  );
};

const ChatList = ({ chats, currentId, mode, onDelete, onNavigate, user }) => {
  const [confirming, setConfirming] = useState(null);
  return (
    <>
      <Link to={askPath(mode)} className="button button--quiet chats__new" onClick={onNavigate}>
        <Plus size={16} aria-hidden="true" /> New question
      </Link>
      {chats.length > 0 && (
        <ul className="chats__list">
          {chats.map((chat) => (
            <li key={chat.id} className={chat.id === currentId ? "chats__current" : undefined}>
              {confirming === chat.id ? (
                <span className="chats__confirm">
                  Delete this chat?
                  <button type="button" className="link" autoFocus onClick={() => onDelete(chat.id)}>
                    Delete
                  </button>
                  <button type="button" className="link" onClick={() => setConfirming(null)}>
                    Keep
                  </button>
                </span>
              ) : (
                <>
                  <Link to={`/ask/${chat.id}`} aria-current={chat.id === currentId ? "page" : undefined} onClick={onNavigate}>
                    {chat.title}
                    {modeOfChat(chat.messages) !== "all" && <span>{modeOf(modeOfChat(chat.messages)).label}</span>}
                  </Link>
                  <button type="button" className="chats__delete" aria-label={`Delete chat: ${chat.title}`} onClick={() => setConfirming(chat.id)}>
                    <Trash2 size={15} aria-hidden="true" />
                  </button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="chats__where">
        {user ? (
          "Chats are saved to your account."
        ) : (
          <>
            Chats are kept in this browser only.
            {supabase && (
              <>
                {" "}
                <Link to="/login">Log in</Link> to keep them.
              </>
            )}
          </>
        )}
      </p>
    </>
  );
};

export default function Chat() {
  const { chatId } = useParams();
  const { user, ready } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const store = useMemo(() => storeFor(user), [user]);

  const [chats, setChats] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState("");
  const [live, setLive] = useState(null); // The chat being answered right now.
  const [picked, setPicked] = useState(null); // A mode chosen midway: { id: chat, mode }.
  const [panelOpen, setPanelOpen] = useState(false);
  const controller = useRef(null);
  const latest = useRef(null);

  useEffect(() => {
    if (!ready) return undefined;
    let current = true;
    setLoaded(false);
    setProblem("");
    store
      .list()
      .then((list) => current && setChats(list))
      .catch(() => {
        if (!current) return;
        setChats([]);
        setProblem("Your saved chats could not be loaded. You can still ask a question.");
      })
      .finally(() => current && setLoaded(true));
    return () => {
      current = false;
    };
  }, [ready, store]);

  const saved = chats.find((c) => c.id === chatId);
  const current = live && live.id === chatId ? live : null;
  const messages = (current ?? saved)?.messages ?? [];
  const busy = Boolean(current?.busy);
  const mode = chatId ? (picked?.id === chatId ? picked.mode : modeOfChat(messages)) : modeOf(params.get("type")).id;

  // Leaving a chat, or the page, stops its answer.
  useEffect(() => () => controller.current?.abort(), [chatId]);

  const ask = useCallback(
    async (question, id, before, chosen) => {
      const mine = new AbortController();
      controller.current = mine;
      const base = [...before, { role: "user", content: question, mode: chosen }];
      let reply = { role: "bot", content: "", pending: true, sources: [] };
      const show = (change, isBusy = true) => {
        reply = { ...reply, ...change };
        if (!mine.signal.aborted || !isBusy) setLive({ id, busy: isBusy, messages: [...base, reply] });
      };
      show({});
      try {
        const result = await askQuestion({
          query: question,
          history: forServer(before),
          mode: chosen,
          signal: mine.signal,
          onSources: (found) => show(found),
          onText: (content) => show({ content }),
        });
        const { response, ...details } = result;
        show({ ...details, content: response, pending: false }, false);
      } catch (error) {
        if (error.name !== "AbortError") {
          show({ pending: false, error: error.message }, false);
          return;
        }
        if (!reply.content) {
          setLive((old) => (old?.id === id ? { id, busy: false, messages: before } : old));
          return;
        }
        reply = { ...reply, pending: false, notice: "You stopped this answer before it finished." };
        setLive((old) => (old?.id === id ? { id, busy: false, messages: [...base, reply] } : old));
      }

      const chat = {
        id,
        title: titleFrom(base[0].content),
        messages: compact([...base, reply]),
        updatedAt: new Date().toISOString(),
      };
      setChats((old) => [chat, ...old.filter((c) => c.id !== id)]);
      store.save(chat).then(
        () => setProblem(""),
        () => setProblem("This chat could not be saved, so it will be lost when you leave the page.")
      );
    },
    [store]
  );

  const start = useCallback(
    (question, chosen, replace = true) => {
      const id = crypto.randomUUID();
      navigate(`/ask/${id}`, { replace, state: { pendingQuestion: question, mode: chosen } });
    },
    [navigate]
  );

  // A question handed over by another page starts a new chat.
  const handled = useRef(null);
  useEffect(() => {
    const { question, pendingQuestion } = location.state ?? {};
    if (!ready || handled.current === location.key) return;
    if (question && !chatId) {
      handled.current = location.key;
      start(question, mode);
    } else if (pendingQuestion && chatId) {
      handled.current = location.key;
      // Cleared so that a reload does not ask it again.
      window.history.replaceState({ ...window.history.state, usr: null }, "");
      ask(pendingQuestion, chatId, [], modeOf(location.state.mode).id);
    }
  }, [location, chatId, ready, mode, start, ask]);

  const submit = (question) => (chatId && messages.length ? ask(question, chatId, messages, mode) : start(question, mode));
  const retry = () => {
    const last = messages.findLastIndex((m) => m.role === "user");
    ask(messages[last].content, chatId, messages.slice(0, last), mode);
  };

  const remove = (id) => {
    const before = chats;
    setChats(chats.filter((c) => c.id !== id));
    if (id === chatId) {
      controller.current?.abort();
      setLive(null);
      navigate("/ask", { replace: true });
    }
    store.remove(id).catch(() => {
      setChats(before);
      setProblem("That chat could not be deleted. Please try again.");
    });
  };

  const turns = toTurns(messages);

  // Bring a new question to the top and leave the page still while the answer
  // fills in below it, so people can read from the start.
  const liveTurns = current ? turns.length : 0;
  useEffect(() => {
    if (liveTurns > 1) latest.current?.scrollIntoView({ block: "start" });
  }, [liveTurns]);

  const waiting = Boolean(location.state?.question || location.state?.pendingQuestion);
  const missing = chatId && loaded && !messages.length && !live && !waiting;
  const last = messages[messages.length - 1];

  return (
    <main id="main" className="chat">
      <aside id="chats" className={`chats${panelOpen ? " chats--open" : ""}`} aria-label="Your chats">
        <button type="button" className="icon-button chats__close" onClick={() => setPanelOpen(false)}>
          <X size={18} aria-hidden="true" />
          <span>Close</span>
        </button>
        <ChatList chats={chats} currentId={chatId} mode={mode} user={user} onDelete={remove} onNavigate={() => setPanelOpen(false)} />
      </aside>

      <div className="chat__body">
        <button type="button" className="icon-button chat__panel" aria-expanded={panelOpen} aria-controls="chats" onClick={() => setPanelOpen(true)}>
          <PanelLeft size={18} aria-hidden="true" />
          <span>Your chats</span>
        </button>
        <div className="chat__scroll">
          {problem && (
            <p className="chat__problem" role="alert">
              {problem}
            </p>
          )}
          {missing ? (
            <div className="chat__empty">
              <h1>That chat is not here</h1>
              <p>
                It may have been deleted, or saved in another browser or account. <Link to="/ask">Ask a new question</Link>.
              </p>
            </div>
          ) : turns.length ? (
            <>
              <h1 className="visually-hidden">{titleFrom(turns[0].question)}</h1>
              {turns.map((turn, index) => (
                <div key={`${chatId}-${index}`} ref={index === turns.length - 1 ? latest : undefined} className={index > 0 && index === liveTurns - 1 ? "turn-slot turn-slot--live" : "turn-slot"}>
                  <Turn id={`turn-${index}`} {...turn} isLast={index === turns.length - 1} onAsk={submit} onRetry={retry} onMove={(question, to) => start(question, to, false)} />
                </div>
              ))}
            </>
          ) : (
            !chatId &&
            loaded && (
              <div className="chat__empty">
                <h1>What happened?</h1>
                <p>Say it the way you would tell a friend. Mention your State and any dates, because deadlines and rules depend on them.</p>
                <ModePicker value={mode} onChange={(id) => setParams(id === "all" ? {} : { type: id }, { replace: true })}>
                  <p>{modeOf(mode).blurb}</p>
                  <Openers mode={mode} recent={recentQuestions(chats)} onAsk={submit} />
                </ModePicker>
              </div>
            )
          )}
        </div>
        <p className="visually-hidden" aria-live="polite">
          {last?.role === "bot" && !busy && last.content ? "The answer is ready." : ""}
        </p>
        {!missing && (
          <div className="chat__ask">
            {turns.length > 0 && (
              <p className="chat__mode">
                <label htmlFor="chat-mode">Chat type</label>
                <select id="chat-mode" value={mode} disabled={busy} onChange={(event) => setPicked({ id: chatId, mode: event.target.value })}>
                  {modes.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </p>
            )}
            <AskBox
              onAsk={submit}
              onStop={() => controller.current?.abort()}
              busy={busy}
              autoFocus={!chatId}
              placeholder={turns.length ? "Ask a follow-up" : modeOf(mode).placeholder}
            />
            <p className="chat__caution">LawPal can be wrong. Check the sections it cites, and see a lawyer when a lot is at stake.</p>
          </div>
        )}
      </div>
    </main>
  );
}
