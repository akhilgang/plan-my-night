# I tried to build an AI agent that plans my evening. The rules-based version won.

*Building on Swiggy's MCP servers with free LLM tiers taught me where agents earn their keep, and where a for-loop and a solver do the job better.*

> **Draft.**

---

## The idea

A Saturday in Bengaluru usually takes four apps and twenty minutes: find something to do, find a table near it, order something sweet for when you get home, and remember that there's nothing for breakfast tomorrow.

Swiggy now publishes all four of those as [MCP](https://modelcontextprotocol.io) servers:

| Server | What it gives you |
|---|---|
| **Scenes** | events, shows, ticket prices and inventory |
| **Dineout** | restaurants, table slots and deals |
| **Food** | menus, delivery ETAs, carts |
| **Instamart** | groceries, your usual items, carts |

That's 63 tools behind one OAuth login. The pitch writes itself: type *"Date night Saturday in Indiranagar, 2 people, ₹2,500, we like stand-up comedy"* and get back a whole evening — the show, a table within walking distance that fits before the curtain, dessert timed for when you're home, and a breakfast basket ready to order at 8 AM — all inside the budget.

Plan My Night is that app. It only reads: it finds and prices options and never books or orders anything.

## Attempt 1: one agent, 63 tools

The obvious first build: give a capable model all 63 tools, a system prompt, and let it loop.

I didn't have a paid model key for this side project, so I wrote a small adapter that speaks the Anthropic SDK's `messages.create` shape on top of OpenAI-compatible APIs and pointed it at free tiers.

**Groq's free tier never made a single tool call.** All 63 tool definitions with their descriptions come to about 26,000 tokens, sent on every request. Every free Groq chat model is capped at 8,000 tokens per minute. Result: HTTP 413 on all ten test prompts, before the model saw anything.

**OpenRouter's free Nemotron 3 Ultra got further.** Its context is huge, and it never invented an ID, though a handful of its calls had invalid arguments. But it explored. Fifteen rounds in, none of the three prompts it got through had finished a plan, and the key's 50 free requests a day were gone by the third prompt.

## Attempt 2: specialists

Next I split the work: one small agent per Swiggy server, each seeing only its own 3–7 read tools, each ending by submitting *IDs* — "event 123, show 456, ticket 789" — into a Pydantic model.

This is where I made the one decision that survived everything after it:

> **The model picks IDs. Code copies the numbers.**

Every tool result is recorded. After an agent submits, `core/hydrate.py` looks each ID up in those recordings and fills in the price, time, coordinates and ETA itself. If an ID isn't in the recordings, it's rejected and counted. A model can choose badly, but it can't invent a ₹499 ticket.

The specialists also never see the user's address. `addressId` and coordinates are removed from the tool schemas the model sees and injected by code.

On Groq's free tier, the specialists passed **4 of 12** live samples. Scenes was fine (3/3). The others failed for reasons that had nothing to do with planning:

- Groq validates tool-call arguments on the server and returns `400 tool_use_failed` instead of the call. My loop never got the chance to say "try again without `sortKey: null`".
- `search_menu`'s JSON schema has an `anyOf` that requires an address or coordinates — the exact fields I'd hidden from the model.
- Instamart's requests, at about 11k tokens, were over the per-minute cap on their own.

## The question that changed the project

Looking at the traces, I asked myself what the agents were actually *deciding*.

- **Scenes:** search events on a date, open a few, pick a show inside the time window with enough tickets. That's a filter and a sort.
- **Dineout:** search near the venue, open a few, keep the ones with an evening slot. A filter.
- **Food:** search the menu for "brownie", keep in-stock items, prefer a short ETA. A filter and a sort.
- **Instamart:** your usual items first, then yogurt, two fruits, dark chocolate ≥ 70%. A shopping list.
- **Combining them:** dinner at least 30 minutes before the show or 15 after, within 2 km of the venue, total under budget, drop dessert before breakfast if money is tight. That's a constraint solver, and an LLM is a poor one.

Every step had one right sequence of calls and a rule for picking. The LLM was being paid — in tokens, rate limits and flakiness — to rediscover a fixed recipe on every run.

So I took the agents out of the main path.

## Attempt 3: rule-based finders, a solver, and an optional LLM

![Architecture](../img/architecture.png)

1. **Request.** A sentence goes to Groq once, in JSON mode, to become `{area, date, party, budget, interests}`. Code validates it: the area must be in a known list, the date within 14 days, party 1–10. If there's no key, or the sentence is unclear, you get a form with the bad field marked. The LLM is never required.
2. **Finders.** Four plain async functions run fixed sequences of Swiggy *read* tools and pick IDs by rule into the same Pydantic models the agents used to submit. Hydration is unchanged: every number still comes from a recorded tool result.
3. **Solver.** Pure Python, 100% test coverage. It enumerates event × table slot × dessert × basket, keeps combinations that fit the time and the budget, and ranks them: complete plans first, then shortest travel, then best match to your interests, then most money left over.
4. **Why-lines.** Groq writes one friendly sentence per plan. A checker extracts every number in that sentence and rejects it if any number isn't in the plan — a price, a time, a distance. A rejected line falls back to a template.

At most three Groq requests per plan, none required. With no API key at all, the app still plans your night.

## What broke anyway

Removing the LLM didn't remove the surprises. These came from the real APIs:

- **Dineout's slots aren't where the docs say.** The output schema says `data.slots`; live, the 336 slots sit in the result's `_meta`.
- **Scenes show times are UTC.** A 12:30 PM IST show comes back as `07:00:00Z`.
- **Restaurant coordinates are hidden in a maps URL.** The top-level latitude and longitude just echo your query; the restaurant's real position is the `destination=` parameter of `locationMapUrl`. Without parsing it, "within 2 km of the venue" can't be computed.
- **Prices come in four formats:** `"₹1000 for two"`, protobuf money `{units, nanos}`, `{mrp, offerPrice}`, and plain integers. One parser, many tests.
- **Events are city-wide.** My first live plan put a show 5.4 km from Indiranagar, while dinner had been searched around Indiranagar, so "dinner near the venue" never held. Dineout now waits for Scenes and searches by each venue's own locality at its coordinates. Dineout search matches text rather than sorting by distance, so the query has to name the place.
- **The gateway rate-limits without telling you how long to wait.** After a day of debugging, every call — even the session handshake — returned 429 with no `Retry-After`. All calls now go through a four-at-a-time throttle, each finder opens fewer results, and the CLI prints one line instead of a stack trace.
- **The live tool count was 63, not the 62 in the docs.** A gift-pack tool from a blog post wasn't in the reference. My registry blocks any tool it hasn't classified, so it was treated as a write until I looked. Lesson: diff against the live `tools/list`.

## Results

| | Prompts finished | LLM requests per plan | Needs a key |
|---|---|---|---|
| One agent, 63 tools, Groq free | 0 / 10 (413 before any call) | — | yes |
| One agent, Nemotron 3 Ultra free | 0 / 3 attempted (daily limit on prompt 3) | 15+ | yes |
| Specialists, Groq free | 4 / 12 server samples | several per server | yes |
| **Rule-based planner** | 10 / 10 ran · 6 plans · 0 with dinner | ≤ 3, optional | **no** |

The live run: *"Date night Sunday in Indiranagar, 2 people, ₹3000, we like stand-up comedy"* → a 7 PM show at Middle Room (₹1,780 for two standing passes), dessert from Food@149 at 9:50 PM and a ₹276 breakfast basket, ₹2,281 in all, in 16 seconds. Dinner was dropped, and the card says so: after the tickets, no table near the venue fit the ₹1,220 left.

All ten prompts then ran live in a median 7.3 seconds, with 10–24 Swiggy calls each, every sentence parsed, and no invented numbers. The results were honest but thin. Six prompts got a plan, none of them with dinner, and four came back over budget. Every plan was the same show. Called with just a location, `discover_events` returns only eight featured events for the next two weeks, so most dates have a single candidate. The data was there behind genre chips (`get_events_collection`). My finder just never asked. That's the price of rules: an agent might have browsed the chips; my for-loop does exactly what I wrote.

Swiggy's gateway also rate-limits a single account hard. It was 429 for about five hours after a day of debugging, and roughly one plan's worth of calls set it off again. That's one more reason the planner makes a fixed, small number of calls instead of letting a model explore.

![A plan card (sample night, recorded Swiggy data)](../img/ui-sample.png)

## What I'd tell someone starting the same project

- **Ask what the model is deciding.** If the answer is "which of these five results matches a rule I could write down", write it down.
- **Keep the LLM at the edges.** Messy input in (a sentence) and friendly output out (a sentence) are where language models are worth it. The middle — which IDs, which times, which totals — belongs to code.
- **Never let a model write a number you'll show a user.** Have it choose IDs; copy the numbers from the source. Then check its prose for numbers too.
- **Free tiers are a design constraint, not a footnote.** 8k tokens a minute rules out "send all the tools every turn" before you write a line of agent code.
- **Make the LLM optional, then test the path without it.** Mine has a form, a template and keyword ranking for every Groq job, and the test suite runs with no key.

The agents weren't wasted. They're how I found the recipe, and the IDs-not-numbers pattern came straight out of them. But the version that ships is a for-loop, a solver and one optional sentence of AI — and it plans the night every time.

---

*Plan My Night is read-only: it never books a table, buys a ticket or places an order. Powered by Swiggy, Dineout and Instamart; events from Swiggy Scenes.*
