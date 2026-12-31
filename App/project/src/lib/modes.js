import modes from "../data/modes.json";
import topics from "../data/topics.json";

export { modes };

/** The mode with this id, or the general one. */
export const modeOf = (id) => modes.find((m) => m.id === id) ?? modes[0];

export const modeOfGroup = (group) => modes.find((m) => m.groups.includes(group)) ?? modes[0];

/** Where a new chat of this kind starts. */
export const askPath = (id) => (modeOf(id).id === "all" ? "/ask" : `/ask?type=${id}`);

/** A chat's mode is that of its latest question, because it can be changed midway. */
export const modeOfChat = (messages) => modeOf(messages.findLast((m) => m.role === "user")?.mode).id;

/** Openers to show when the server cannot be reached. */
export const fallbackOpeners = (id) =>
  modeOf(id).defaults.map((topicId) => {
    const topic = topics.find((t) => t.id === topicId);
    return { q: topic.starter, topic: topicId, label: topic.label, reason: "common" };
  });

/** Turns the first site's /service-chat/<name> addresses into a mode. */
export const modeFromOldAddress = (name) => {
  if (/personal|family/i.test(name)) return "family";
  return /business|consumer|criminal/i.test(name) ? "business" : "all";
};
