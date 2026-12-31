# LawPal

Ask a question about Indian law and get an answer in plain words, with the section it rests on beside it.

**Live:** [law-pal.vercel.app](https://law-pal.vercel.app)

![Home page](ss/home.png)

LawPal covers 111 central Acts, including the 2023 criminal codes, the four labour codes and the Income-tax Act, 2025. It began as the project described in [LawPal: A Retrieval Augmented Generation Based System for Enhanced Legal Accessibility in India](https://arxiv.org/abs/2502.16573).

## What it does

- **Cited answers.** The model may only use the sections it is given. Each citation opens the statute text in the margin, and any section number that does not exist is flagged.
- **Four kinds of chat.** General, Family and home, Business work and consumer, and Police crime and rights. Each looks in its own Acts first, asks for the facts that matter there and has its own opening questions. A question in the wrong chat is still answered, with a link to the right one.
- **Law that updates itself.** The server checks for newer text and recent amendments every day and switches to them while running. See [below](#how-the-law-stays-current).
- **Current law.** The old sections people remember (420, 498A, 302) bring up the ones that replaced them. A hand-kept [list of changes](Server/corpus/updates.json) overrides statute text that rules or amendments have overtaken.
- **What to ask next.** Follow-ups are filtered to things the library can answer, skip what was already covered, and favour deadlines, because those expire.
- **A library.** Every Act can be browsed and searched, with an old-to-new converter for the criminal codes.
- **Live court records and judgments**, optionally, for signed-in users, within a daily spending cap.
- **Voice** input and read-aloud in 12 languages, where the browser supports them.

![An answer with its sources](ss/chat.png)

## How it works

```
question ──► planner (small model) ──► search ──► answer (large model) ──► checks ──► reader
              restates it in the        exact section numbers               citations,
              words a statute uses      + everyday-problem map              invented sections,
                                        + meaning (Pinecone vectors)        follow-ups
                                        + keywords (SQLite FTS5)
```

**Retrieval.** Every section in force is split into passages, embedded with `multilingual-e5-large` (1,024 dimensions) and stored in a Pinecone serverless index with cosine similarity. A question is embedded as it was asked and again as the planner restated it, so a question in Hindi or Marathi can reach an English statute directly. The nearest sections are then combined with keyword matches, named sections and the everyday-problem map by weighted reciprocal rank fusion. If Pinecone cannot be reached, the rest still answers.

The [paper](https://arxiv.org/abs/2502.16573) describes an earlier design with FAISS. Pinecone keeps the same idea, dense retrieval over legal text, in an index that survives restarts and updates in place.

| Path | What is there |
|---|---|
| `Server/app.py` | The API |
| `Server/retrieval.py` | Section references, topics, keyword and vector search |
| `Server/llm.py` | Prompts, streaming, citation clean-up, reference checks |
| `Server/recommend.py` | Follow-up questions, openers, helplines |
| `Server/updater.py`, `Server/news.py` | Keep the law current while the server runs |
| `Server/ecourts.py`, `Server/caselaw.py` | Paid lookups: court records and judgments |
| `Server/corpus/` | The law, and how it is refreshed. Read [NOTICE.md](Server/corpus/NOTICE.md) |
| `Server/evals/` | Search quality test |
| `App/project/` | The website (React, Vite, plain CSS) |

## Run it

You need Python 3.11 or later, Node 22 and a [Groq](https://console.groq.com/keys) key.

```bash
cp .env.example .env            # set GROQ_API
pip install -r Server/requirements.txt
cd Server && python app.py      # http://127.0.0.1:5050
```

```bash
cd App/project
npm install
npm run dev                     # http://localhost:5173
```

That is enough to try it as a guest, with keyword search only. To add the rest:

| To add | Do this |
|---|---|
| Accounts, saved chats, contact form | Create a Supabase project, run `Server/schema.sql` in its SQL editor, enable email sign-in, and set the Supabase values in `.env` and `App/project/.env` |
| Semantic search (recommended) | Set `PINECONE_API`. The server creates a new index, `lawpal-acts`, and fills it by itself, which takes about 20 minutes on Pinecone's free plan. Until `updates.vectorsReady` on `/health` is true, search uses keywords alone. The old `lawpal` index is not used and can be deleted |
| Live court records | Set `ECOURTS_API_KEY` ([eCourtsIndia](https://ecourtsindia.com/api/docs)). A named case costs at most Rs 2.10 |
| Judgment search | Set `INDIAN_KANOON_TOKEN` ([Indian Kanoon API](https://api.indiankanoon.org)). Rs 0.50 a search |

Paid lookups run only for signed-in users and stop at Rs 10 per user and Rs 50 in total each day. Change that with `ECOURTS_USER_DAILY_BUDGET_INR` and `ECOURTS_DAILY_BUDGET_INR`. The spending record is a SQLite file, so set `ECOURTS_STORE_PATH` to a persistent disk in production.

## Deploy

- **API:** `docker build -f Server/Dockerfile .` from the repository root, or `Server/Procfile`. Set `CORS_ORIGINS` to the website's address, and `TRUST_PROXY=1` behind a proxy. Rate limits are kept per process, so stay on one worker.
- **Website:** a static Vite build. On Vercel, set the root directory to `App/project`, and set `VITE_API_URL`, `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`.
- Deploy both together. The first version's `/<service>/chat` address is gone.

## How the law stays current

Nothing to merge or deploy. A background thread in the server runs one check at start-up, one when an API key is added, and then one every 24 hours:

1. **Statute text.** It reads the fingerprint of the [upstream dataset](https://github.com/GSMS-B/indian-legal-knowledge-base-json). If that has changed, it downloads the text, checks each Act, rebuilds the search index beside the live one and switches over. An Act that lost sections, shrank, was mostly reworded or contains anything that is not statute text keeps its old version. New Acts are added by themselves.
2. **News.** It asks a Groq model with web search for amendments, start dates and rules from the last 60 days. An item is kept only if it links to a `gov.in`, `nic.in` or PRS page, and that page names the Act. The server opens the page itself if the search did not return it.

The website reads all of this from the API, so it does not need a rebuild either. Everything found this way is marked as unreviewed, on the page and to the model.

| Setting | What it does |
|---|---|
| `DATA_DIR` | Where newer law is kept. Point it at a persistent disk (a volume on Railway). Without one, the text is fetched again after each deploy, but the list of news found so far starts empty |
| `UPDATE_HOURS` | How often to check. `0` turns it off |

On Railway, a volume belongs to root and the Docker image does not run as root, so also set `RAILWAY_RUN_UID=0`.

To see what happened, open `/health` on the API and read `updates`: the last run, errors, Acts that were held back, and what changed. To run a check now: `cd Server && python updater.py`.

What it cannot do: the upstream dataset is one person's project, and if it stops, only the news check keeps going. The news check can miss things. To confirm a reported change, or add one, edit `corpus/updates.json`.

If Groq retires a model, the server moves to the closest one still offered and logs it.

To bring the shipped copy up to date in the repository, run `python corpus/refresh.py` in `Server/`, or start the "Refresh the law" workflow, which opens a pull request.

## Test

```bash
cd Server && pip install -r requirements-dev.txt && python -m pytest tests
cd Server && python evals/run.py --misses
cd App/project && npm test
```

With Pinecone set up, `python evals/run.py --compare` scores keywords, Pinecone alone and both together on the same questions, as a table.

Search quality with keywords and topics only, without the planner or Pinecone:

| Question set | Right section in the top 6 | Right section first |
|---|---|---|
| Everyday questions, tuned on (45) | 100% | 93% |
| Everyday questions, held out (45) | 100% | 82% |
| Story-like questions (40) | 78% | 48% |

The story-like set scored 63% and 43% before any fix was made with it in view, which is the fairer guess for wording nobody planned for. The questions and the search descriptions had the same author, so treat all of this as a regression test, not a benchmark. Answer quality has no automated test.

## Limits

LawPal explains the law. It does not give legal advice. It has central law only: no State Acts, few rules, and no full judgments. [NOTICE.md](Server/corpus/NOTICE.md) lists the known gaps in the text.
