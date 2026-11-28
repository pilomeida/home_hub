# Home Hub plan

**The only plan for the Hub (2026-11-19).** It replaces the work list (`docs/architecture/work-list.md`, moved here),
the backlog in `docs/privacy/DECISIONS.md`, the phase table of the Conditions master plan and the privacy phase (d)
plan. Anything pending goes here and nowhere else. Decisions stay in DECISIONS.md, the design in ARCHITECTURE.md, the
evidence in `docs/architecture/findings.md`; the dashboard (https://claude.ai/artifact/FAy2A5HYWy4bqk6u5AsRTa) is a
view of this file, and when they disagree this file wins.

**Goal.** One place for the family's admin life: anything can be brought in, it is read, sorted and remembered, and
the family can look it up, ask about it, and be told when something needs them. Built as functions (bring in, read
and check, sort and remember, review, answer, prompt, run and trust) over categories (Money, House, Health,
Insurance, and later Identity & Legal, Vehicles, Education). Knowledge sits in three layers: **tables** for numbers
and dates, the **wiki** for standing facts (each with its sources, its subject and when it was true), **search over
papers** for the long tail. A kind of paper gets its own reader only once the same exact question keeps being asked
about it.

**Now (2026-11-28):** step 15 is built and live; its first run on a purchase waits for Pedro to approve the CREATE order (#278) or the AEG invoice (#100) in the Inbox; steps 1 to 14 are done; step 12 landed 2026-11-24 with the 199 filed papers renamed. Nothing is scheduled next. Step 9 D12 is parked until Pedro uploads new Health papers (section 3). What waits on Pedro is in section 2: the 69 Inbox papers to approve on their new cards, and Rute's Santander access to renew.

**How this file is kept (Pedro, 2026-11-19).** This is the live document that rules execution, updated as work
happens, not afterwards: a new task is written in before it starts; a change to a task is edited into its entry,
dated; a slice that starts sets "Now"; a slice that lands is marked in its step (✅ date and commit, or ◐ with what is
left), and a finished step moves to section 4. Every commit touching Hub code carries this file (a hook refuses
one that does not; "PLAN-EXEMPT: <reason>" only for work no step covers). Rules in `CLAUDE.md`.

**Running it without Pedro (2026-11-19).** `/goal execute PLAN.md` runs section 1's steps in the order listed (1 → 5, then 10, then 6 → 9), slice
by slice (the lettered items), with no input from Pedro. What it may do, what it decides, and when it stops:
- **Authority.** Pedro's standing OK (2026-11-04) plus this section: commit, push and deploy each green slice; run
  one-off scripts on the server under the protocol below; refresh the dashboard when a step finishes.
- **Each slice:** tests first (test data from the production path; privacy tripwires for any new reader), the
  targeted tests green, commit with PLAN.md updated, deploy (`git subtree push --prefix="Home & Family" home_hub main`;
  the suite gates it), then check the live Hub: health page answers, journal clean, Problems page has nothing new.
- **Server scripts** (filling text, re-reading statements, merging pages): the nightly backup plus a named copy
  first; a dry run whose output is read; apply only when it changes nothing outside the slice's scope; check after;
  record counts in the step.
- **Decides on its own** every technical choice, recorded in the step as "(Claude, date)". Defaults already taken:
  FTS5 with diacritics folded (Portuguese); a paper with no text is read by the AI at its own level, in batches; AI
  rules below confidence 0.8 are saved switched off; review items snooze for 7 days; statement-to-feed matching
  within 3 days; lab test names: exact alias, then a near match of at least 0.9 (Python's difflib, no new
  dependency); Identity papers suggested High, contracts, letters, vehicles and education Mid; expiry reminders 60
  days ahead for passports and ID cards, 30 days for the rest; Health follow-up to-dos 14 days ahead.
- **Pedro's answers that set what the family sees** are written into steps 1, 3 and 6 (2026-11-19). A new question
  of that kind that is not answered here: take the choice that follows the existing pages, record it as "(Claude,
  date; Pedro may change)", and list it at the end of the run.
- **Not in the run:** step 2f (jev). Section 2 does not block: step 5 aims at the two benchmark cases on file
  (`cintramedica-lab-2024-11`, `hsm-doppler-2026-03`) and takes more when Pedro sends them; step 7c is built without
  the calendar. The files step 4c re-reads are on the server (documents 2, 22, 33; Revolut 2022-08 → 2026-08 is
  document 51).
- **Stops and asks Pedro only when:** a deploy or migration fails twice; a dry run would change or remove data
  outside its slice; a live balance, loan or budget total moves by more than a cent without the slice explaining
  it; anything would let a High or Health paper reach a lower route; a test would have to be weakened to pass; an
  AI step would cost more than €5 (the gateway's spend guard also refuses); the other session's uncommitted work
  would be overwritten; a slice of step 10 would need a data-model or reader change, or a page would show less or
  different data than before the redesign.
- **Resuming:** the "Now" line is where a run picks up after a break or a context reset.

**How a step is done.** Each step ships as green slices: tests, commit, deploy, then any one-off script on the server.
"Done when" names what a test shows. IDs in brackets are the old work list's (A–E), so code comments saying
"work-list C2" point here. Size: S under half a day, M one to two days, L three days or more. Reuse: only
MIT/Apache/BSD code is adapted, with attribution; GPL/AGPL projects give ideas only.

---

## 1. Next, in order

The order follows what each step needs from the one before: text of every paper first (search and the readers build
on it), then the memory of answers and the one review queue (every later step sends its doubts there), then the money
accuracy work, then Health reading, subjects in the wiki, Health conditions (a condition is a subject), and new
categories last (they need search, reminders and the review queue). Clean-up rides along: when a step touches code a
D item names, that D item is done in the same step.

Nothing is scheduled after step 12. A new step comes from Pedro, a finding or a bug, and goes here first.

**Step 13 — Home and Overview tidy-up (Pedro, 2026-11-26), S.** ✅ 2026-11-26. (a) Home shows one ask box: the large "Ask the Hub"
stays, the small "Ask or search…" in the bar is not shown on Home (other pages keep it). (b) Overview: the "2026-11 ▾"
and "vs Previous month ▾" pills did nothing; removed (Claude, 2026-11-26, a control that does nothing is a defect;
the months the cards cover are already their columns). Done when: Home's page has one search/ask form, Overview has
no dead pills. Pedro's questions answered in chat: light = the whole month, dark = the same months up to today's day;
1M…24M = the average month over the last 1…24 complete months.
(c) A one-line key under the charts that show a whole month and its same-day part (Pedro, 2026-11-26, changing his
2026-11-19 "no legend" rule): "Dark: up to the 26th, like this month so far. Light: the whole month.", plus what 1M…24M
are on Overview; one helper (`charts.key`) replaces the three hand-typed hints (Claude, 2026-11-26, per W2). ✅ 2026-11-26.

**Step 14 — An email with no file is itself the paper (Pedro, 2026-11-28), S.** Order confirmations (and the like)
arrive forwarded with no attachment, yet prove the purchase: date, product, price, addresses, buyer; they serve for
warranties. An email from an approved sender with no usable file but with text becomes one paper: a PDF the Hub makes
from it (who sent it, when, its subject, its text, a forwarded message's own header included), into the Inbox like any
paper, guessed and approved as usual. Choices (Claude, 2026-11-28): any such email, not only orders (Goal: anything can
be brought in; Discard is there for the rest); an order confirmation is a House "Warranty / invoice", no new kind (S4);
the original email stays in the mailbox's Hub-Processed folder. An email with too little text (under 40 characters)
still goes to Problems as before. Done when: the CREATE order email, sent directly and forwarded, lands in the Inbox
as a PDF whose text has the order number, date, product and price; a second copy is a duplicate. A long email whose
only pictures sit inside its text keeps its words (the pictures are part of it); a short note with a pasted photo
keeps the photo. ✅ 2026-11-28.

**Step 14b — the Hub knows the family again (found 2026-11-28 on the CREATE order, Pedro: fix it), S.** The guess
said "Pedro Almeida" was not family: Pedro, Rute, Matias and Vicente had been merged into their full-name records
and the merge dropped the family mark, so the Hub saw no family at all. A merge now keeps it; a migration marks again
every person a family alias leads to; a name matches a family member when its words are all in theirs with the same
first word ("Pedro Almeida" is "Pedro Nuno dos Santos Almeida"), never when two could be meant (Claude, 2026-11-28,
per Q1). Done when: on a made-up Hub merged like the live one, the family is four people and "Pedro Almeida" is Pedro. ✅ 2026-11-28.

**Step 15 — A purchase brings its own papers (Pedro, 2026-11-28), L.** For a bought item the Hub goes online and
finds its manual and instructions, its warranty terms, the shop's return policy and how to return it; it files each
as what it is, under the item, so the wiki and Ask can answer any question about the item. Return papers are taken
out of use once the return period ends, and warranty terms once the warranty ends, each leaving a dated note on the
item ("removed: the return period ended on …"). Pedro's choices (2026-11-28): the Hub goes online for this on its
own; "instructions" in the removal rule means the return instructions, not the manual (the manual stays).
Search (Pedro, 2026-11-28, after checking the setup): through the llmsel gateway, not a new account: a search door of
its own (POST /search) that takes one search phrase and nothing else, so no family paper can reach a search engine
(the reason for llmsel's no-add-ons rule, which stays for every other call); OpenRouter's web search, Exa engine,
about €0.006 a search, about €0.05 a purchase, in llmsel's usage log and under its cap.
Claude's choices (2026-11-28): what is found becomes an ordinary paper (a PDF
kept as it is, a web page made into a PDF as in step 14), filed straight away, no Inbox, with where it came from;
manuals file as the item's own kind (House appliance / Outdoor gear), two new kinds "Warranty terms" and "Return
policy" (each with its own question: until when, S4); the return period is read from the policy by the AI and
checked by code (Q1), 14 days from delivery when an online purchase's policy says none (the EU minimum); the warranty
end is the one the item already has (stated, else the 3-year legal guarantee); taking a paper out of use follows the
Hub's one rule (out of the wiki, search, Ask and House; row and file kept, marked removed), the note goes on the
item's wiki page, sourced by the purchase paper. Products first (items on a House purchase paper); a service bought
(its terms, its cancellation period) is a later slice.
- 15a Find and file: a search client (and its fake), the finder per item and kind, the two new kinds, a job that
  looks for papers of items not yet searched (a few a run), what was found per item kept (item_papers). ✅ 2026-11-28
  (built and deployed; runs live once the key is on the server).
- 15b Ask answers from them: Ask's search finds the found papers by the words inside (same index as Ask's
  find_sources). ✅ 2026-11-28.
- 15c Removal: the same job takes out of use the return papers past their date and warranty terms past the warranty
  end, and writes the note (on the item's wiki page and its House card). ✅ 2026-11-28.
- 15d The search through llmsel (2026-11-28): llmsel's POST /search, the Hub's search client on it, Tavily removed.
  ✅ 2026-11-28 (llmsel a9edeb7 and two fixes; Hub e1ce621); a live search returned 5 pages, billed $0.0073.
  Not yet run on a purchase: no House purchase is filed yet (the CREATE order #278 and the AEG invoice #100 wait in
  the Inbox).
Done when: on a made-up Hub, an order confirmation for an air fryer gets its manual, warranty terms and return
policy filed under the air fryer, Ask answers "how long can I return it?" from them, and after the return date the
return policy is out of use with its note.

---

## 2. Waiting on Pedro
Each needs his hands or his call; nothing in section 1 waits on them unless it says so. As last recorded (date in
brackets); tick off here when done.
| What | Unblocks |
|---|---|
| Approve the CREATE air-fryer order (#278) and the AEG invoice (#100) in the Inbox: the first House purchases, so step 15 looks for their manuals, warranty terms and return policies within the hour; then look at what it filed on the House page (2026-11-28) | Step 15 seen working |
| Look at what step 12 did: the 69 Inbox papers on their new cards (approve each; the AEG invoice no longer needs an item name), and a few renamed papers on Papers (each shows "came in as" its old name) (2026-11-24) | Step 12 seen by Pedro |
| Renew Rute's Santander access; ask her to look for a card/data-sharing setting in her Santander app (her card 5990 is not returned) (2026-11-03) | Her card in the feed; else her monthly statements stay the route |
| Emanuel's €15,000: when it was received, and anything paid back before 2025-10-10. Eduardo's balance before 2025-10-10 (2026-11-03) | Loans shown correctly |
| 3–5 Health papers from other providers (another lab, a clinic letter, a prescription, an insurer statement, a scan or photo), with the expected result where he has it; review paper 200's page (2026-10-19) | Step 5 benchmark |
| Approve the proposed Health areas, people and topics from papers 199 and 200 (2026-10-28) | Moves into the step-3 queue once built |
| Payee names for the numbers in `docs/unnamed-payment-entities.md` (2026-10-28) | Step 2 rules |
| Configure `/privacy`; decide "Levels are binding" and "Hide personal details"; whether Ask and the wiki check may read High papers (2026-10-15) | Levels enforced everywhere |
| Four Inbox papers: AEG appliances invoice (100; its item name comes from the guess since 2026-11-24), social-security notification (160), IRS receipt (168), paid 2022 IUC notice (161) (2026-10-18) | Filing; step 1 can take them as "Other papers" |
| File the papers waiting for a category as **Other papers** from the Inbox (choose "Other papers › Other paper", leave the details empty: the Hub reads them): contracts 144, 169, 170; bank letters 165–167; diploma 164; and 160, 161, 168 above. The run's server permission did not allow approving Inbox papers for you (2026-11-19) | They become searchable and readable by Ask |
| Whether the insurance booklets (CPAP/CGAP, 48–59 pages) should be read, not just filed (2026-10-18) | — |
| Re-point the gateway's `hub/classification` pairing to a cheap model (reclassify ~1 min per merchant) (2026-10-06) | Faster sorting |
| Tier for the Privatemode rows gpt-oss-120b and deepseek-ocr-2 (2026-10-15) | More High models |
| Google Calendar set-up for Health appointments (`docs/SYSADMIN.md`, "Google Calendar") | Step 7c bookings reach the calendar (7c is built without it) |
| Matias's loan: reconcile where it stands (he parked it, 2026-11-03) | — |
| The live smoke test together: a Telegram upload, an emailed bill, approve, discard, a duplicate, a stranger's message; and a few real Ask questions (2026-10-28) | Confidence in the channels |


**Choices made for Pedro during the run (2026-11-19 → 2026-11-20; Pedro may change any of them).** Each is also in
its step; tell Claude which to change.
| Where | The choice |
|---|---|
| Step 1 | Search results are shown to every family member, with each paper's level |
| Step 2 | "Approving in the Inbox writes one rule" only when "Remember this" is ticked |
| Step 5 | A new lab test is asked about only when it looks like one already listed; a history point shows once on a person's results while each paper keeps what it printed |
| Step 6 | "Vodafone Portugal" as Amigo's name; loan instalments are not spending; the English names for areas, topics and page titles (Portuguese kept as aliases) |
| Step 7 | Health follow-up reminders 14 days before; the Portuguese and English follow-up words |
| Step 10 | Built before steps 6–8 so their pages came out in the new look; Home's earnings leave out the family's own transfers and "available" is cash minus bills due this month; the Waiting count leaves out unconfirmed merchants (their own line in the queue); the tab names Family and Dates; a person's tile shows the full name as printed; while one person is chosen, commitments and papers with no person are left out; 10g: Ask's actions are a to-do (Undo), and after a confirm card: mark a bill paid, approve the Inbox papers the Hub is sure of, give a merchant its category (no re-reading a statement: there is no "read again" for statements); a file with no question asks the AI nothing; Ask never reads an unfiled paper |
| Step 8 | Identity papers always High, reminded 90 days before; the holder kept as a name on the paper leading to its subject; the reminder days for vehicles, education and pets; Education under Papers, Vehicles and Pets under Things; school fees as Education papers with a To-Do rather than bills under Money; a car's and a pet's insurance stay under Insurance |

---

## 3. Parked (not scheduled)
- Step 9 D12, Health reading "first time right" (parked by Pedro 2026-11-21 until he can upload new Health
  documents): built against 3–5 Health papers from other providers and his first corrections of a field the Hub got
  wrong. Its parts: findings written as prose kept as their own records; a person's corrections remembered per
  provider; shaded bands on lab sheets (needs a second PDF reader and a sheet that has them); the benchmark grows with
  each paper.
- Share a person's Health records with a doctor (an export).
- Hard deletion of a stored file (withdrawing everything derived and hiding it is built; raw files stay immutable).
- Backups of Health data following the document and data levels (a separate discussion).
- Privatemode: speech-to-text adapter (whisper-large-v3); refresh the EUR rate on a schedule; Novita on the Mid veto
  list.
- "Hide personal details" for PDFs and photos (today text only; such calls are blocked and flagged).
- A saved Ask answer written while levels were off can keep details of a type later left out; the Inbox AI suggestion
  and the wiki's "existing pages" list at filing are not level-scoped (check against A3's fail-closed gate before
  treating as open).
- Known behaviours kept on purpose: bulk-classify totals include held lines; a bank printing only daily balances flags
  the whole broken day; statements with no balances stay "unverified".
- Check on the next real email that a signature logo lands under "Not added" and a real photo is kept.
- A web-upload retry queue; a plain message when an upload is over 100 MB, checked before it is sent.
- Tidy Health topics no paper uses any more; dates in insurance descriptions as yyyy-mm-dd.
- Link Matias's future transfers to his loan (not every transfer is a loan: a rule a person confirms, after step 2).
- Check the unexplained `matias` entry in the server's linger list.

---

## 4. Done
Details are in git history (`git log -- "Home & Family"`), ARCHITECTURE.md and DECISIONS.md.
| When | What |
|---|---|
| 2026-11-24 | **Step 12** the Inbox sorts every paper by what it is (designed with Pedro 2026-11-23; 12a–12c live by 7efea60, 12d–12e live 8a6c315 → 537e619): papers have a type, no catch-all; the guess reads the caption first and says area, kind or a new one, who, items with rooms, tags, a date to act on and the filed name; the Inbox card shows "What the Hub read", item rows with rooms and warranty end, New badges, and approving creates new rooms, people, areas and kinds; approval files the paper under its name (`date · kind · what it is · who or item`, no accents; "came in as" keeps the old name, downloads carry the new one), tags and who stored, one House card per item, House filters by room, every people page follows the Who chip, and the kind's fields the guess answers are not asked again (live: the AEG card asks only the warranty end, the diploma only the school). 12e on live: backups before-12d/12e/12e-apply-2026-11-24.db; 199 filed papers renamed (163 from what the Hub holds, 36 read by the AI at their own level, none kept), 14 re-dated from the date in the name they came in with; a second run of both changes nothing. Choices (Claude, per W2/S5): companies named short, an insurer not said twice, a family member by their name, a statement by its account, a date in the old name before the arrival day. The full text of the step is in git history (PLAN.md before this commit) |
| 2026-10-15 | Privacy levels (house_low/mid/high, fail-closed, Privatemode for High), the `/privacy` page, recognition and "What is this?", statements checked to the cent with To-check, Problems, Schedules (the old phase (d) plan) |
| 2026-10-16 → 10-21 | Health cluster live; checks and benchmark; papers say why they were made; outline, conclusions and numbers per section; written reports by their outline; topic baseline; read twice (Conditions phases 1 and 1B) |
| 2026-10-28 | Billing is not Health (bills go to Bills); every Health paper read twice, differences flagged |
| 2026-11-03 | **A1–A5** safety: nightly off-server backups and a snapshot before every migration; tests gate the deploy, pinned dependencies; privacy gate fails closed; failed presses show the three-part banner; notice bugs fixed. **C6** phone notices: bank access expired, a job failing, a bill due within 3 days, a new loan red flag; once each, one reminder, quiet at night |
| 2026-11-03 → 11-05 | **B** foundation: glossary and renames (B1), the kind carries its level, reader and filing (B2), one spending tree (B3), Coming up (B3b), registry of subjects slice 1 (B4), bank lines take their statement's level (B5), every paper has a kind (B6), one copy of each paper and no voids (B7) |
| 2026-11-19 | **Step 4 (C5)** statements against the bank feed (371d90c → f597040): a statement line the feed or another statement of the account already holds is kept but settled by its twin (dimmed, linked, counted once; checked lines untouched); a new Money kind "Credit card statement" through the normal intake (Rute's by Telegram, checked to the cent); the bank-download wrapper stripped on every channel; a line type in the reader's own words no longer refuses a statement. Re-read on the server: Santander 2024-03 (104 lines), 2025-02 (108), 2022-08 (1), all adding up; live totals unchanged (the only move was the 18:30 bank sync's five lines). Leftover D11 (document 51) in step 9 |
| 2026-11-19 | **Step 5 (C4)** shared reading blocks, Health first (39aa82a → e5680ae): one reading block (one error type, Portuguese numbers and dates, a 25 MB guard before upload); lab results matched to known tests, one line per test on a person's results page (88 live results → 65 tests; a new test is asked only when it looks like one listed: 3 asked); lab sheets get topics; one check-result shape for the statement, positions, card and Health checks, Health doubts on "Waiting for you"; "Read again" keeps a person's fields; the PDF's own layout settles headings and references; wrapper headings dropped; a finding or reference cut short completed from the second reading; a provider learnt once from the names a person confirmed. Benchmark: 0/2 before, 2/2 on two runs after (the benchmark now reads as the Hub does; `--fresh` without what it has learnt). Choices (Claude; Pedro may change): a new test is asked only when it looks like one listed; a history point shows once on a person's results while each paper keeps what it printed; the benchmark runner stays with Health until a second reader has cases; the benchmark reads with what the Hub has learnt. Leftover D12 in step 9 |
| 2026-11-20 | **Step 6 (E3, C7)** wiki facts point at subjects, and answers agree (5333737, 77499c9, 4de8954): each wiki page carries the subject it is about; a provider written another way leads to its one page and one "provider" value (Amigo's four spellings are aliases of Vodafone Portugal; 21 pages given subjects, 44 keys folded, 124 facts before and after); Home, the Overview, Ask and the budget count spending one way, and Home names what it leaves out (loan instalments, moves between own accounts); areas, topics and page titles in English with the Portuguese kept as aliases (6 areas joined, 2 conditions and 3 topics renamed). Choices (Claude; Pedro may change): "Vodafone Portugal" as Amigo's name; loan instalments are not spending; the five translations |
| 2026-11-20 | **Step 7** Health conditions, follow-ups, visits and medication (77499c9, 4de8954): a condition per person, suggested on each paper and confirmed by a person, old guessed labels proposed on Waiting for you; follow-ups become Health To-Dos 14 days before they are due and reach the phone once, proposed from a paper's words; visits, notes and medication with every change kept, one timeline per condition; Ask's conditions tool at High; the Overview's Health card never names a condition. Left: bookings to Google Calendar once Pedro sets it up (section 2). Choices (Claude; Pedro may change): reminders 14 days before; the Portuguese and English follow-up words |
| 2026-11-20 | **Step 8** new categories (2816bfc, 24a9d14; live 039ce55, deploy run 44819070261 green after two stops at the test gate): Identity & Legal (always High, renewal To-Do 90 days before expiry, told once on the phone); Contracts and Letters as kinds of Other papers; Vehicles, Education and Pets on shared paper pages, one typed reader and date reminders. Live check: /identity, /vehicles, /education, /pets, /other, /search and the money pages load; no new problem. Refile of Other papers on live: backup, dry run 0, applied 0 (no paper is filed under Other papers yet; 69 wait in the Inbox). With it went step 9 D1, D2, D4, D5, D6, D7, D10 |
| 2026-11-20 | **Step 9** clean-up (7187d0c, b4e7260, bfbf9e5, 04e777c, db4797a, 6639a7e, a178e3a, ad3158e, a37bfc9; all live by c77005f): dead tables and columns retired (D1); router logic into services, no router imports a router, tree slugs named once (D2); no swallowed failure in the intake paths (D3); one money, date and message format (D4); long jobs in their own scheduler lane (D5); docs up to date (D6); links checked in the test database (D7); payee numbers, payment texts and supermarkets as Pedro's rules, 4,041 texts unchanged (D8); new merchants asked of the AI together (D9); Health outlines on Waiting for you (D10); Revolut 2022-08 → 2023-12 read in parts and filed, 584 lines, totals unchanged (D11). D12 moved to section 2: it waits on Pedro's papers |
| 2026-11-23 | **Step 11** desktop UI rework (Pedro's screenshots, 2026-11-23; 7c1ab11, cafec77, f994a69, af77579): 11a type grows with the screen (15px → 20px) and one 96rem content width shared by header, section row and page, the section's pages beside search; 11b plain elements take Home's look, older page styles on the tokens (rem, sentence case, light-only), one orange per form, the listed pages restyled, `docs/STYLE.md` written and referenced from CLAUDE.md; 11c every page about one paper shows what was read beside a small first-page preview (one include, drawn on the server, kept in `data/previews/`), opening on Full view or Side by side. Choices (Claude): the sizes and the 96rem width; Full view first; no Side by side under 900px. Pedro saw it on his screen and approved the look, 2026-11-23 |
| 2026-11-21 | **Step 10** UI redesign, Option A (slices a–i; 10a–10f, 10h, 10i live 2026-11-19 → 11-20, see git; 10g live 2026-11-21: d91a0b9, 060f73f): one stylesheet and one chart component on Pedro's scale rule; the menu, header and phone bar; Home; Money with category history; Waiting for you card by card and merchants in bulk; Health person-first, Papers, Coming up, the gear; "Add a paper" and the light approve card; the Who chip; Ask's answer card (one sentence, one visual from the cited data, sources, Open the page / Save to wiki), actions in three tiers (a to-do with Undo; mark a bill paid, approve sure Inbox papers, give a merchant its category after Do it; never delete, privacy or bank connections) kept in `ask_actions`, and a file attached to a question going to the Inbox as a suggestion. The full text of the step is in git history (PLAN.md before this commit) |
| 2026-11-19 | **Step 3 (C1)** one review queue, "Waiting for you" (db786d8 →): `review_items`, the `/waiting` page with area filters, 50 a page, "Ask me in a week" (7 days), "Remember this answer" (writes a step-2 rule); one count in the menu in place of the To-check counter. On it: AI answers saved switched off, To-check lines, statements that don't add up, Needs Review's unconfirmed merchants (1,138 money items live), Health areas, people and topics, Inbox "Same person?"; one question per thing; an answer given on an item's own page closes it with that answer's who and when. Leftover D10 in step 9 |
| 2026-11-19 | **Step 2 (C2, C3)** one memory of past answers (d0f2c6a → 7be06d1): the `rules` table and one reader (a person, then the AI, then the system; then priority); provider and recognition rules moved in; confirming a merchant writes one person's rule (92 earlier confirmations given theirs on the server) and no batch pass overrides it; the merchant AI states its confidence, below 0.8 its rule is saved switched off and the merchant waits in Needs Review; a provider written two ways resolves to one merchant through a rule, and merges remember each spelling; a paper's kind is decided once (the bill-or-statement prompt after approval is gone). Leftovers D8, D9 in step 9. "Approving in the Inbox writes one rule" read as: with "Remember this" ticked (Claude, 2026-11-19; Pedro may change) |
| 2026-11-19 | **Step 1 (E2)** search over papers (83a96f2, 6f3f46b): every filed paper has its text (`paper_texts`: 191 own PDF text, 4 read by the AI, 4 with nothing readable, of 199 on file), FTS5 search with accents folded behind a box at the top of the menu and inside Ask's `find_sources` (privacy tripwires cover it), the hourly "Paper text" job, **Other papers** (catch-all, offered by the Inbox when nothing fits), unsupported or oversized files listed under "Not added". Choices recorded in git (commit 83a96f2) and ARCHITECTURE.md; "search results are shown to every family member, with each paper's level" (Claude, 2026-11-19; Pedro may change) |
| 2026-11-17 | Hardening: a deploy that cannot back up stops plainly; nightly privacy self-test; to-dos with no house area. **E1** facts say when they were true; 8 Telecom and MetLife facts fixed |
