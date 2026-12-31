import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, Mic, Square } from "lucide-react";
import { LANGUAGES } from "../lib/text";

const LANGUAGE_KEY = "lawpal-voice";
const MAX_CHARS = 4000;

export const voiceLanguage = () => {
  try {
    return localStorage.getItem(LANGUAGE_KEY) || "en-IN";
  } catch {
    return "en-IN";
  }
};

const VOICE_ERRORS = {
  "no-speech": "Nothing was heard. Try again, closer to the microphone.",
  "not-allowed": "Your browser is blocking the microphone. Allow it in the site settings, then try again.",
  "audio-capture": "No microphone was found.",
  "language-not-supported": "Your browser cannot take dictation in this language.",
};

/** Dictation through the browser's own speech recognition. */
const useDictation = (language, onText) => {
  const Recognition = typeof window === "undefined" ? null : window.SpeechRecognition || window.webkitSpeechRecognition;
  const active = useRef(null);
  const [listening, setListening] = useState(false);
  const [problem, setProblem] = useState("");
  const deliver = useRef(onText);
  deliver.current = onText;

  const stop = useCallback(() => active.current?.stop(), []);
  useEffect(() => () => active.current?.abort(), []);

  const start = () => {
    setProblem("");
    const recognition = new Recognition();
    recognition.lang = language;
    recognition.onresult = (event) => deliver.current(event.results[0][0].transcript);
    recognition.onerror = (event) => {
      if (event.error !== "aborted") setProblem(VOICE_ERRORS[event.error] || "Voice input stopped working. Type your question instead.");
    };
    recognition.onend = () => {
      active.current = null;
      setListening(false);
    };
    active.current = recognition;
    try {
      recognition.start();
      setListening(true);
    } catch {
      setProblem("Voice input could not start. Type your question instead.");
    }
  };

  return { supported: Boolean(Recognition), listening, problem, toggle: listening ? stop : start };
};

export default function AskBox({ onAsk, onStop, busy = false, autoFocus = false, label = "Your question", placeholder }) {
  const [text, setText] = useState("");
  const [language, setLanguage] = useState(voiceLanguage);
  const field = useRef(null);
  const voice = useDictation(language, (heard) => setText((old) => (old ? `${old.trimEnd()} ${heard}` : heard)));

  useEffect(() => {
    // On a touch screen this would throw the keyboard up over the page.
    if (autoFocus && window.matchMedia("(pointer: fine)").matches) field.current?.focus({ preventScroll: true });
  }, [autoFocus]);

  // Grow with the text, up to the limit set in the stylesheet.
  useEffect(() => {
    const element = field.current;
    element.style.height = "auto";
    element.style.height = `${element.scrollHeight}px`;
  }, [text]);

  const submit = (event) => {
    event?.preventDefault();
    const question = text.trim();
    if (busy) return;
    if (!question) {
      field.current.focus();
      return;
    }
    setText("");
    onAsk(question);
  };

  const onKeyDown = (event) => {
    // isComposing: Enter confirms a word in Indic-language keyboards rather than sending.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
  };

  const chooseLanguage = (event) => {
    setLanguage(event.target.value);
    try {
      localStorage.setItem(LANGUAGE_KEY, event.target.value);
    } catch {
      // The choice lasts until the page closes.
    }
  };

  return (
    <form className="ask" onSubmit={submit}>
      <label className="visually-hidden" htmlFor="ask-field">
        {label}
      </label>
      <textarea
        id="ask-field"
        ref={field}
        rows={1}
        maxLength={MAX_CHARS}
        value={text}
        placeholder={placeholder}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      <div className="ask__tools">
        {voice.supported && (
          <div className="ask__voice">
            <button type="button" className={`icon-button${voice.listening ? " icon-button--on" : ""}`} onClick={voice.toggle} aria-pressed={voice.listening}>
              <Mic size={18} aria-hidden="true" />
              <span>{voice.listening ? "Listening" : "Speak"}</span>
            </button>
            <label className="visually-hidden" htmlFor="ask-language">
              Language you will speak
            </label>
            <select id="ask-language" value={language} onChange={chooseLanguage}>
              {LANGUAGES.map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </div>
        )}
        {busy && onStop ? (
          <button type="button" className="button ask__send" onClick={onStop}>
            <Square size={14} aria-hidden="true" /> Stop
          </button>
        ) : (
          <button type="submit" className="button ask__send" disabled={busy}>
            Ask <ArrowUp size={16} aria-hidden="true" />
          </button>
        )}
      </div>
      {voice.problem && (
        <p className="ask__problem" role="alert">
          {voice.problem}
        </p>
      )}
    </form>
  );
}
