# I built a multi-agent evening planner on Swiggy's MCP servers with free AI models. Plain code ended up doing most of the work.

*What broke, what the numbers said, and why the AI ended up at the edges of the app instead of in the middle.*

> **Draft.** Lines marked ⟨tonight⟩ get filled in from the live re-run in `docs/results.md`.

---

## The idea

A Saturday in Bengaluru usually takes four apps and twenty minutes. You find something to do, then a table near it, then order something sweet for when you get home, and then remember there's nothing for breakfast tomorrow.

Swiggy now publishes all four of those as [MCP](https://modelcontextprotocol.io) servers:

| Server | What it gives you |
|---|---|
| **Scenes** | events, shows, ticket prices and inventory |
| **Dineout** | restaurants, table slots and deals |
| **Food** | menus, delivery ETAs, carts |
| **Instamart** | groceries, your usual items, carts |

That's 63 tools behind one OAuth login. The pitch writes itself. You type *"Date night Saturday in Indiranagar, 2 people, ₹2,500, we like stand-up comedy"* and get back a whole evening, inside the budget:
- the show;
- a table within walking distance that fits before the curtain;
- dessert timed for when you're home;
- a breakfast basket ready to order at 8 AM.

Plan My Night is that app. It only reads: it finds and prices options and never books or orders anything.

When Swiggy's MCP stack launched, the obvious way to build on it was multi-agent ([others have written that up](https://medium.com/data-science-collective/swiggy-launched-a-35-tool-mcp-stack-so-i-built-a-multi-agent-to-choose-my-next-meal-3c2097ddca5a)). Give an AI model the tools and let it figure out the steps. That's where I started too.

## The constraint: ₹0 of AI

This was a side project, so I gave myself one rule: no paid model API. Everything runs on free tiers. I wrote a small adapter that speaks the Anthropic SDK's `messages.create` shape on top of OpenAI-compatible APIs, so I could swap providers without touching the agents.

That constraint shapes everything below. A strong paid model would very likely have done better than the free ones did. **This post is about what you can build at ₹0, and what the free tier teaches you about where AI earns its cost.** It's not a claim that agents can't do this.

## Attempt 1: one agent, 63 tools

The first build: give a model all 63 tools and a system prompt, and let it loop.

**Groq's free tier never made a single tool call.** All 63 tool definitions with their descriptions come to about 26,000 tokens, and they're sent on every request. Every free Groq chat model is capped at 8,000 tokens per minute. The result was HTTP 413 (request too large) on all ten test prompts, before the model saw anything.

**OpenRouter's free Nemotron 3 Ultra got further.** Its context is huge, and it never invented an ID, though a handful of its calls had invalid arguments. But it explored. Here's how its three prompts went:
- Two prompts hit my 15-round cap without finishing a plan.
- The third ran out of the key's 50 free requests a day.
- Together they used about 1.5 million input tokens and produced no plan.

## Attempt 2: one agent per server

Next I split the work: one small agent per Swiggy server. Each saw only its own 3–7 read tools and ended by submitting *IDs* ("event 123, show 456, ticket 789") into a Pydantic model.

This is where I made the one decision that survived everything after it:

> **The model picks IDs. Code copies the numbers.**

Every tool result is recorded. After an agent submits, `core/hydrate.py` looks each ID up in those recordings and fills in the price, time, coordinates and delivery time itself. If an ID isn't in the recordings, it's rejected and counted. A model can choose badly, but it can't invent a ₹499 ticket.

The agents also never see the user's address. `addressId` and the coordinates are removed from the tool schemas the model sees, and code fills them in.

On Groq's free tier, the per-server agents passed **4 of 12** live samples. Scenes was fine (3/3). The others failed for reasons that had nothing to do with planning:

- Groq checks tool-call arguments on its own servers and returns `400 tool_use_failed` instead of the call. My loop never got the chance to say "try again without `sortKey: null`".
- `search_menu`'s JSON schema has an `anyOf` that requires an address or coordinates, which are exactly the fields I'd hidden from the model.
- Instamart's requests, at about 11k tokens each, were over the per-minute cap on their own.

## The question that changed the project

Looking at the traces, I asked what the agents were actually *deciding*.

- **Scenes:** search events on a date, open a few, pick a show inside the time window with enough tickets. That's a filter and a sort.
- **Dineout:** search near the venue, open a few, keep the ones with an evening slot. A filter.
- **Food:** search the menu for "brownie", keep in-stock items, prefer a short delivery time. A filter and a sort.
- **Instamart:** your usual items first, then yogurt, two fruits, and dark chocolate of at least 70%. A shopping list.
- **Combining them:** dinner ends at least 30 minutes before the show or starts 15 after, within 2 km of the venue, with the total under budget; drop dessert before breakfast if money is tight. That's a constraint solver, and an LLM is a poor one.

Every step had one right sequence of calls and a rule for picking. The LLM was being paid, in tokens, rate limits and flakiness, to rediscover a fixed recipe on every run.

So I moved the AI to the edges.

## Attempt 3: AI at the edges, code in the middle

![Architecture](../img/architecture.png)

1. **Edge: reading your sentence.** A sentence goes to Groq once, in JSON mode, and comes back as `{area, date, party, budget, interests}`. Code then validates it:
   - the area must be in a known list;
   - the date must be within 14 days;
   - the party must be 1–10 people.

   If there's no key, or the sentence is unclear, you get a form with the bad field marked.
2. **Middle: finders.** Four plain async functions run fixed sequences of Swiggy *read* tools and pick IDs by rule. They fill the same Pydantic models the agents used to submit. Hydration is unchanged: every number still comes from a recorded tool result.
3. **Middle: solver.** Pure Python, with 100% test coverage. It tries every combination of event, table slot, dessert and basket, keeps the ones that fit the time and the budget, and ranks them: complete plans first, then shortest travel, then best match to your interests, then most money left over. If no event fits, the evening becomes dinner near your area, dessert and breakfast, and the card says why.
4. **Edge: the "why" line.** Groq writes one friendly sentence per plan. A checker extracts every number in that sentence and rejects it if any number isn't in the plan, whether a price, a time or a distance. A rejected line falls back to a template.

At most three Groq requests per plan, and none of them required. With no API key at all, the app still plans your night.

## What broke anyway

Taking the LLM out didn't take out the surprises. These came from the real APIs:

- **Dineout's slots aren't where the docs say.** The output schema says `data.slots`; live, the 336 slots sit in the result's `_meta`.
- **Scenes show times are UTC.** A 12:30 PM IST show comes back as `07:00:00Z`.
- **Restaurant coordinates are hidden in a maps URL.** The top-level latitude and longitude just echo your query. The restaurant's real position is the `destination=` parameter of `locationMapUrl`, and without parsing it, "within 2 km of the venue" can't be computed.
- **Prices come in four formats:** `"₹1000 for two"`, protobuf money `{units, nanos}`, `{mrp, offerPrice}`, and plain integers. One parser, many tests.
- **Events are city-wide.** My first live plan put a show 5.4 km from Indiranagar, but dinner had been searched around Indiranagar, so "dinner near the venue" never held.
  - Dineout now waits for Scenes and searches by each venue's own locality, at the venue's coordinates.
  - Dineout's search matches text rather than sorting by distance, so the query has to name the place.
- **The featured list is tiny.** Called with just a location, `discover_events` returns 8 featured events for the next two weeks.
  - My first ten-prompt run therefore planned the same show for every prompt.
  - The genre lists (`get_events_collection`) need IDs from `collectionChips`, which came back empty.
  - The finder now also runs `search_events` for each interest and keeps the Bengaluru results.
  - That's the price of rules: an agent might have tried that on its own, while my for-loop does exactly what I wrote.
- **The gateway rate-limits without saying how long to wait.** A day of debugging got every call, even the session handshake, a 429 with no `Retry-After`. It cleared after about five hours, then tripped again after about one plan's worth of calls.
  - All calls now go through a four-at-a-time throttle.
  - The eval stops at the first rate-limited prompt instead of sending more calls into a blocked gateway.
- **The live tool count was 63, not the 62 in the docs.** A gift-pack tool from a blog post wasn't in the reference. My registry blocks any tool it hasn't classified, so it was treated as a write until I looked. Lesson: compare against the live `tools/list`.

## Results

| | Prompts finished | LLM requests per plan | Needs a key |
|---|---|---|---|
| One agent, 63 tools, Groq free | 0 / 10 (413 before any call) | — | yes |
| One agent, Nemotron 3 Ultra free | 0 / 3 attempted (daily limit on the third) | 15+ | yes |
| One agent per server, Groq free | 4 / 12 server samples | several per server | yes |
| Rule-based planner, first live run | 10 / 10 ran · 6 plans · 0 with dinner · all the same show | ≤ 3, optional | **no** |
| **Rule-based planner, after the fixes** | ⟨tonight⟩ | ≤ 3, optional | **no** |

The first live run took a median 7.3 seconds per prompt, with 10–24 Swiggy calls each. Every sentence was read correctly and no number was invented. But the results were thin. Six prompts got a plan, none with dinner, and four came back over budget, all because of that 8-event featured list.

⟨tonight: the re-run with interest search and the no-event fallback, measured the same way: plans, plans with dinner, distinct events, latency, calls.⟩

![A plan card (sample night, recorded Swiggy data)](../img/ui-sample.png)

## The limits of this test

- **Free models only.** The agent numbers say what free tiers can do, not what agents can do.
- **Ten prompts, one account, run once.** Swiggy's rate limit made repeated runs impractical. Treat these as a build log's numbers, not a benchmark.
- **Read-only.** Nothing is booked or ordered, so the hardest part of a real product, taking money safely, isn't tested here.

## What I'd tell someone starting the same project

- **Ask what the model is deciding.** If the answer is "which of these five results matches a rule I could write down", write the rule down.
- **Keep the LLM at the edges.** Reading messy input (a sentence) and writing friendly output (a sentence) is where a language model is worth it. The middle (which IDs, which times, which totals) belongs to code.
- **Never let a model write a number you'll show a user.** Have it choose IDs and copy the numbers from the source. Then check its prose for numbers too.
- **Free tiers are a design constraint, not a footnote.** 8k tokens a minute rules out "send all the tools every turn" before you write a line of agent code.
- **Make the LLM optional, then test the path without it.** Mine has a form, a template and keyword ranking for every Groq job, and the test suite runs with no key.
- **Rules only find what you tell them to look for.** Plan for that, and measure it. My first live run was what showed me the event list was too small.

The agents weren't wasted. They're how I found the recipe, and the IDs-not-numbers pattern came straight out of them. ⟨tonight: one closing line that matches the re-run's numbers.⟩

---

*Plan My Night is read-only: it never books a table, buys a ticket or places an order. Powered by Swiggy, Dineout and Instamart; events from Swiggy Scenes.*
