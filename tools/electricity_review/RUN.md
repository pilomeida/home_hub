# The electricity review, every quarter: how a run goes (PLAN step 18)

A scheduled Claude task on Pedro's computer runs this the last Monday of March, June, September and December, the
first on 2027-03-29. It repeats the analysis of 2026-12-07, with the same steps, principles and checks, and ends with a
heads-up on the Hub that stays until Pedro says he has gone through it. If no review lands within 7 days of the due
date, the Hub's Problems page says so (job `electricity_review_watch`).

The figures are code on the Hub (`app/services/electricity_review.py`, `electricity_offers.py`), so every run gets them
the same way. Claude's part is judgment: finding and reading offer documents, the wording of the deck, and saying what
matters. Code checks that part: an offer's prices must reproduce its own ficha's examples, and our regulated figure
must match the one the bills print.

Never copy the Hub's database off the server: it holds Health. Only the review's JSON comes back.

## 0. Before starting
- Server: `ssh root@167.233.51.113 true` must answer. If it does not, stop and say so: the server is unreachable (it
  was once suspended for an unpaid bill), and nothing can be computed.
- Read the Hub's `docs/PLAN.md` step 18 and "Waiting on Pedro". The EDP switch date tells when the 20% discount ends
  (12 months after the switch). If it is still unknown, say so in the summary.

## 1. Bills (steps 1 and 2 of the analysis)
Every electricity bill is in the Hub, and the Hub reads and checks each one (step 17's checks). If `compute` (step 3
below) lists bills with no lines ("read before the Hub kept each line"), read them again first, on the server:
`cd /srv/home-hub/app && sudo -u home-hub /srv/home-hub/venv/bin/python scripts/reread_utility_bills.py --apply`.
Bills held on Waiting for you and missing bills are named in the review. Look in the Hub's Inbox for electricity
bills still waiting to be approved, and name them in the summary.

## 2. The market (step 6)
Write `input.json` in a fresh folder under `~/Documents/Electricity/reviews/<quarter>/`:
- `offers`: the best single-rate and two-rate offers for 6.9 kVA, taken from ERSE's price list and simulator
  (https://simulador.precos.erse.pt/), then each from its supplier's own documents (ficha normalizada and price table),
  saved to that folder. Each offer is written in the shape of `app/data/electricity_offers/*.json`: prices before VAT,
  discount and how long it lasts, who qualifies, lock-in, conditions, and **the examples its ficha prints** (a month's
  price for a given kWh, before VAT; the fichas use a 30.4-day month). An offer with no example cannot be used. Check
  again for each offer: lock-in, how long a price holds, how long a discount lasts and who qualifies; whether the
  social tariff carries over. Coopérnico stays a benchmark only if its monthly prices are published.
  EDP Digital 20% (the offer we are on) is added by the Hub; if EDP's prices changed, add a new dated file for it to
  `app/data/electricity_offers/` through the Hub's normal commit, not here.
- `regulated`: ERSE's regulated prices for 6.9 kVA single-rate (and two-rate), before VAT, each with its `start` and
  `end` dates, covering every bill. The Hub checks them against the bills that print their difference to the regulated
  tariff (the Coopérnico bills); if they do not match within €0.50 a bill, only printed figures are used.
- `since` (optional): leave it out to cover every bill.

## 3. Compute on the Hub (steps 3, 4, 5, 7)
```bash
ssh root@167.233.51.113 'cd /srv/home-hub/app && sudo -u home-hub /srv/home-hub/venv/bin/python scripts/electricity_review.py compute' < input.json > review.json
```
`review.json` has every bill's figures (kWh, VAT split, days, parts, price per kWh and per day, social discount,
off-peak share by band, the bill rebuilt from its lines and whether that gives the printed total), each offer priced on
every bill, totals by season, the off-peak share and the break-even share between a single-rate and a two-rate offer,
the running total against the regulated tariff, and `problems`: every check that failed, in plain words. Read
`problems` first. A bill whose rebuild does not give its printed total makes every offer priced on it untrustworthy:
say so, do not hide it.

## 4. Our pattern against the assumptions (step 7)
From `review.json`: single-rate against two-rate (`break_even` against our `off_peak_share`; we were at 34% over
24 months and 31.5% in 2026, against about 44% needed on EDP Digital); the social tariff still on the bills
(`social_discount` below zero); the end of EDP's 20% (from the switch date: what the year after costs at full price,
the offer named "…, after the discount").

## 5. Outputs (step 8 and Pedro's choices of 2026-12-07)
- **Workbook, added to:**
  `python tools/electricity_review/add_quarter_to_workbook.py review.json <quarter> ~/Documents/Electricity/electricity-2024-11_to_2026-10.xlsx`,
  then recalculate it with the xlsx skill's `recalc.py`; it must report no errors. The tool keeps a copy of the
  workbook as it was.
- **Deck, a new one each quarter, like "Our electricity, 24 months"**
  (https://claude.ai/artifact/N4ZSYKSP6oLqpC8eTHauvd): read that deck first and follow its order, look and voice
  (cover, headline, seasons, time of day, where the money goes, social tariff, price, against the regulated tariff,
  what is ahead, the options with links to each offer, against our supplier, sources and caveats). Every figure comes
  from `review.json`; nothing is typed by hand. Publish it as a new artifact titled
  "Our electricity, <quarter>", private to Pedro.
- **Caveats, stated plainly:** what is an estimate, which bills are missing or held, which prices are not known.

## 6. Land the heads-up
```bash
ssh root@167.233.51.113 'cd /srv/home-hub/app && sudo -u home-hub /srv/home-hub/venv/bin/python scripts/electricity_review.py land --quarter <quarter> --for <Pedro's email, as given in the scheduled task> --deck-url <deck URL> --workbook "<workbook path>" --summary "<3 to 5 plain sentences>"'
```
The summary says what changed since last quarter, what the bills cost against the best offer and the regulated
tariff, and the one thing to look at. Dates as yyyy-mm-dd, money in euros. It shows on Home with the deck link and the
workbook path, and one Telegram message goes out; it stays until Pedro presses "I've gone through it".

If the run cannot finish (the server unreachable, a check that fails in a way that makes the figures wrong), do not
land a partial review: end with what failed and what Pedro can do. The Hub raises it on Problems 7 days after the due
date if nothing lands.
