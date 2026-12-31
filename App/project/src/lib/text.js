/** Turns [1] into a link the Markdown renderer can draw as a citation mark, tight
 * against the word before it. */
export const linkCitations = (markdown, sourceCount) =>
  markdown.replace(/ ?\[(\d{1,2})\](?!\()/g, (match, n) => (Number(n) >= 1 && Number(n) <= sourceCount ? `[${n}](#source-${n})` : match));

/** What a screen reader voice should say: the words, without Markdown or citation marks. */
export const toSpeech = (markdown) =>
  markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[(\d{1,2})\]/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*_`#>|~]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

export const LANGUAGES = [
  ["en-IN", "English"],
  ["hi-IN", "हिन्दी"],
  ["mr-IN", "मराठी"],
  ["bn-IN", "বাংলা"],
  ["gu-IN", "ગુજરાતી"],
  ["ta-IN", "தமிழ்"],
  ["te-IN", "తెలుగు"],
  ["kn-IN", "ಕನ್ನಡ"],
  ["ml-IN", "മലയാളം"],
  ["pa-IN", "ਪੰਜਾਬੀ"],
  ["or-IN", "ଓଡ଼ିଆ"],
  ["ur-IN", "اردو"],
];

const SCRIPTS = [
  [/[\u0980-\u09ff]/g, "bn-IN"],
  [/[\u0a80-\u0aff]/g, "gu-IN"],
  [/[\u0b80-\u0bff]/g, "ta-IN"],
  [/[\u0c00-\u0c7f]/g, "te-IN"],
  [/[\u0c80-\u0cff]/g, "kn-IN"],
  [/[\u0d00-\u0d7f]/g, "ml-IN"],
  [/[\u0a00-\u0a7f]/g, "pa-IN"],
  [/[\u0b00-\u0b7f]/g, "or-IN"],
  [/[\u0600-\u06ff]/g, "ur-IN"],
];

/** The language to read text aloud in, judged by its script. Hindi and Marathi
 * share one, so the person's own choice decides between them. */
export const speechLanguage = (text, preferred = "en-IN") => {
  const count = (pattern) => (text.match(pattern) || []).length;
  const letters = count(/\p{L}/gu) || 1;
  if (count(/[\u0900-\u097f]/g) / letters > 0.3) return preferred === "mr-IN" ? "mr-IN" : "hi-IN";
  const found = SCRIPTS.find(([pattern]) => count(pattern) / letters > 0.3);
  return found ? found[1] : "en-IN";
};

export const formatDate = (iso) => {
  if (!/^\d{4}-\d{2}-\d{2}/.test(iso || "")) return iso || "";
  return new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
};
