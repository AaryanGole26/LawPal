# Where this data comes from

| File | Source | Terms |
|---|---|---|
| `acts/*.json`, `old_new.json` | [Indian Legal Knowledge Base](https://github.com/GSMS-B/indian-legal-knowledge-base-json) by G. M. S. Bugatha, v3.2.1 (December 2026), parsed from India Code and Gazette of India PDFs. Section mappings derive from the NCRB Sankalan tables. | CC BY 4.0. Changed here: headings, amendment marks and line breaks cleaned; 111 of 150 Acts kept; notes added to four mappings. |
| `offences.json` | [bns-sections](https://github.com/JasonTKG/bns-sections), from the First Schedule of the BNSS, 2023 | Text of an Act |
| `topics.json`, `modes.json`, `plain.json`, `updates.json`, `catalogue.json` | Written for LawPal | Same licence as this repository |

This is not an official copy. The authoritative text is on [India Code](https://www.indiacode.nic.in/) and in the Gazette of India.

## Known gaps

- 75 sections have a heading but no text upstream, and are marked `"missing": true`: Transfer of Property Act 114A to 136 (gifts and exchanges), Arbitration Act 43G and Part II, Special Marriage Act 45 to 50, IT Act 84 to 90, and a few others. LawPal does not cite them and says so on their page.
- The text has some PDF extraction slips, such as a stray space inside a word.
- The IPC, CrPC and Evidence Act come from consolidated web PDFs, not India Code.
- State Acts and amendments, and most rules, are not included.
- Left out because their start date was not confirmed: Tribunals Reforms Act, 2026, Bankers' Books Evidence Act, 2026, Delimitation Act, 2026.

## While the server runs

`updater.py` lays newer upstream text and `news.py` lays reported changes over these files, in `DATA_DIR`. The files here are not touched. 39 upstream Acts are left out on purpose and listed in `SKIPPED` in `updater.py`; any other Act that appears upstream is added.

## Changing it

- `python corpus/refresh.py` pulls the latest upstream text. It stops if sections vanish or shrink.
- `updates.json` is kept by hand. Add an entry when a change affects how a section reads, with a source. If it names a section and a `note`, that note is shown under the section and given to the model.
- `plain.json` holds everyday descriptions used only for search. They are never shown.
- `topics.json` holds the problems on the home page, their governing sections and the follow-up questions.
- `modes.json` holds the kinds of chat: the Acts each looks in first, its topics and what the model is told.
- After editing any of these, run `python corpus/export.py` and the tests.
