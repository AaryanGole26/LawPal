import { describe, expect, it, vi } from "vitest";
import tables from "../../data/converter.json";
import { askQuestion, parseEvents } from "../api";
import { compact, recentQuestions, titleFrom } from "../chats";
import { convert } from "../convert";
import { linkCitations, speechLanguage, toSpeech } from "../text";

describe("converter", () => {
  it.each([
    ["IPC", "420", "318(4)"],
    ["IPC", " 498a ", "85"],
    ["CRPC", "154", "173"],
    ["IEA", "65B", "63"],
  ])("%s %s is now %s", (code, input, expected) => {
    expect(convert(tables, code, input).to[0].n).toBe(expected);
  });

  it("says when a section was dropped, and why", () => {
    const result = convert(tables, "IPC", "377");
    expect(result.to).toEqual([]);
    expect(result.note).toContain("Navtej");
  });

  it("returns null for what the old code never had", () => {
    for (const input of ["", "abc", "999", "0"]) expect(convert(tables, "IPC", input)).toBeNull();
  });
});

describe("event stream", () => {
  it("keeps an unfinished event for the next chunk", () => {
    const [events, rest] = parseEvents('event: delta\ndata: {"text":"a"}\n\nevent: del');
    expect(events).toEqual([{ event: "delta", data: { text: "a" } }]);
    expect(rest).toBe("event: del");
  });

  const respond = (text, size) => {
    const bytes = new TextEncoder().encode(text);
    const body = new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
        controller.close();
      },
    });
    vi.stubGlobal("fetch", async () => new Response(body, { status: 200 }));
  };

  it("survives chunks that split words, events and Hindi letters", async () => {
    for (const size of [1, 3, 7, 1000]) {
      respond('event: sources\ndata: {"sources":[]}\n\nevent: delta\ndata: {"text":"नोटिस"}\n\nevent: delta\ndata: {"text":" भेजें"}\n\nevent: done\ndata: {"response":"नोटिस भेजें"}\n\n', size);
      const seen = [];
      const result = await askQuestion({ query: "q", history: [], onText: (t) => seen.push(t) });
      expect(seen.at(-1)).toBe("नोटिस भेजें");
      expect(result.response).toBe("नोटिस भेजें");
    }
  });

  it("reports an error event and a stream that just ends", async () => {
    respond('event: error\ndata: {"error":"Try later","code":"LLM_UNAVAILABLE"}\n\n', 50);
    await expect(askQuestion({ query: "q", history: [] })).rejects.toThrow("Try later");
    respond('event: delta\ndata: {"text":"half"}\n\n', 50);
    await expect(askQuestion({ query: "q", history: [] })).rejects.toThrow("cut off");
  });
});

describe("text", () => {
  it("links only citations that have a source", () => {
    expect(linkCitations("Pay [1]. See [9] and [a](b).", 2)).toBe("Pay[1](#source-1). See [9] and [a](b).");
  });

  it("reads out words, not marks", () => {
    expect(toSpeech("**Send** a notice [1].\n- [Form](http://x)")).toBe("Send a notice . - Form");
  });

  it("picks a voice by script", () => {
    expect(speechLanguage("Send a notice")).toBe("en-IN");
    expect(speechLanguage("नोटिस भेजें NI Act")).toBe("hi-IN");
    expect(speechLanguage("नोटीस पाठवा", "mr-IN")).toBe("mr-IN");
    expect(speechLanguage("அறிவிப்பு அனுப்பு")).toBe("ta-IN");
  });
});

describe("saved chats", () => {
  it("drops unfinished messages and long statute text", () => {
    const saved = compact([
      { role: "user", content: "q" },
      { role: "bot", content: "a", sources: [{ act: "BNS", n: "2", text: "x".repeat(5000) }] },
      { role: "bot", content: "", pending: true },
      { role: "bot", content: "", error: "failed" },
    ]);
    expect(saved).toHaveLength(2);
    expect(saved[1].sources[0].text.length).toBeLessThan(710);
    expect(saved[1].sources[0].trimmed).toBe(true);
  });

  it("titles a chat with whole words", () => {
    expect(titleFrom("My cheque bounced")).toBe("My cheque bounced");
    expect(titleFrom(`${"word ".repeat(30)}`)).toMatch(/word…$/);
  });

  it("lists recent questions newest first", () => {
    const chat = (...q) => ({ messages: q.flatMap((c) => [{ role: "user", content: c }, { role: "bot", content: "x" }]) });
    expect(recentQuestions([chat("a", "b"), chat("c")])).toEqual(["b", "a", "c"]);
  });
});
