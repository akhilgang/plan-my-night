# I scrapped my AI evening planner and built a recipe-to-cart app instead

*The AI makes one request; plain rules do the rest. Type "paneer butter masala for 4, under ₹600" and get a priced Instamart cart in seconds. The hard part wasn't the AI. It was a search box that answers "apple" with an iPhone.*

---

## Where this started

My first project on Swiggy's MCP servers was **Plan My Night**: one sentence in, a whole Bengaluru evening out (a show, a table nearby, dessert, tomorrow's breakfast). It touched all four servers (Scenes, Dineout, Food and Instamart) and 63 tools.

It taught me three things:

1. **Free models can't drive 63 tools.** Groq's free tier hit "request too large" before making a single call. OpenRouter's free Nemotron explored for 1.5 million tokens without producing a plan.
2. **Plain rules could.** A rule-based planner with AI only at the edges worked. My last 10-prompt run parsed all 10 prompts and built 6 plans in a median 7.3 s.
3. **The API budget is the real constraint.** That one run cost 164 Swiggy calls. Swiggy rate-limits the whole account, so after a run like that every server answers HTTP 429 (too many requests) for hours.

An evening plan needs four servers to cooperate, on the right date, at the right time, near each other. Most of my 10 plans had no dinner, because the tables simply weren't there. That's a lot of moving parts for one answer.

So I asked a smaller question: **what would work for sure?**

## The idea

You're cooking tonight. You know the dish, not the shopping list. And even with a list, turning "400 g paneer" into "which pack, how many, how much" means scrolling an app.

**Recipe Cart** does exactly that:

> *Paneer butter masala for 4, under ₹600* → paneer, tomatoes, onions, butter, cream… each matched to an Instamart product, with the right pack count, Swiggy's own price, a total against your budget, and a clear list of what it couldn't find.

One server (Instamart), three read tools, about 10 calls per dish. If you like the list, it can add the items to your Instamart cart, but only after showing you exactly what will change and waiting for you to confirm. Checkout and payment stay in the Swiggy app.

![Architecture](../img/architecture.png)

## The rules I set before writing code

- **At most one AI request per dish.** The AI is optional; the app works without a key.
- **Every price and pack size comes from a Swiggy tool result.** The AI never produces a number the user pays.
- **Nothing changes without a confirm.** Searching is read-only. The one write the app can make is `update_cart`, behind a review-and-confirm step. `checkout`, `clear_cart` and the payment tools are blocked in the code, not just unused.
- **No silent swaps.** If the cart changes your product to fit the budget, it says so.
- **About 10 calls per dish,** because the rate limit is shared across the whole account.

## Step 1: dish → ingredients (the only AI step)

Groq's free tier is limited to 8,000 tokens a minute and 100 requests a day per model. That's useless for a tool-calling agent, but plenty for one small JSON request:

```
system: Turn a dish request into a grocery list … Return JSON
        {"dish", "servings", "items": [{"name", "search", "qty", "unit": "g|ml|pcs", "optional"}]}
user:   paneer butter masala for 4
```

I tried three dishes. Each took one request: paneer butter masala came back with 9 items in 1.9 s, veg pulao with 16 and masala omelette with 7.

The quantities were the weak part: 200 g of paneer for four people, 3 eggs for 3 omelettes. So the app treats them as **suggestions**. It labels them that way, and uses them only to choose how many packs to buy. Each item is validated on its own: a negative quantity or a unit like "cups" drops that item, not the whole list.

There are two ways around the AI:

- **A built-in recipe book**: 22 everyday dishes, written for 4 and scaled to the servings asked (pieces round up). It's used with no key, or when Groq answers 429, times out or returns bad JSON.
- **Your own list**: "paneer 400 g, fresh cream 200 ml, eggs 6" skips the AI entirely.

Then a **pantry filter** drops salt, oil and common spices. They're listed as *"skipped, you probably have these"*, with a checkbox to include them.

## Step 2: Instamart search is noisy

One `search_products` call per ingredient, at most 4 at a time, plus one call to `your_go_to_items` so your usual brands rank first.

Here's what the recorded searches actually return:

| Query | Products returned | From "similar products" | Real matches kept |
|---|---|---|---|
| apple | 46 | 40 | 6 |
| banana | 40 | 29 | 6 |
| yogurt | 87 | 61 | 15 |

"Apple" brings back two iPhones (₹1,59,449 and ₹1,73,949), an apple cider vinegar supplement, sparkling water and an ORS drink. "Banana" brings back apples, onions and banana chips. "Yogurt" brings back blueberry cups, mango smoothies, protein milkshakes and mishti doi.

An LLM could sort this out, but it would cost a request per ingredient and still pick the iPhone now and then. Rules do it in microseconds, and they're testable.

## Step 3: picking a product, with rules

`match.py` keeps a product only if:

1. **Its name contains the ingredient**, singular or plural ("tomato" → "Hybrid Tomatoes"), or a known alias ("curd" → dahi, yogurt). An alias match ranks below a match on the ingredient's own name.
2. **It isn't a variant you didn't ask for**: chips, flavoured, mix, sauce, juice, smoothie, protein, raw… unless your ingredient contains that word. "Raw banana" still finds raw bananas.
3. **It's in stock.**
4. **The units make sense**: anything counted in pieces is never sold by the millilitre. That rule came from a test. With the real apples marked out of stock, the next "best" apple was an ORS drink, and after that, the iPhone.

The survivors are ranked in this order:
1. your usual items;
2. a match on the ingredient's own name over an alias;
3. Swiggy's direct results over its "similar" suggestions;
4. **the cheapest way to cover the quantity**;
5. price per unit;
6. rating.

The fourth one matters. Ranking by price per gram alone picks bulk packs: for 500 g of yogurt, *400 g × 3* is the cheapest per gram, at ₹637 for 1.2 kg. Ranking by what it costs to cover 500 g picks *85 g × 6* (510 g, ₹328). Ranking by price per piece also lets an apple cider vinegar supplement (15 pieces for ₹249) beat real apples, which is why direct results come before suggestions.

## Step 4: packs, counts and the budget

Instamart describes a pack as free text. `packs.py` reads the formats in the recorded data: `"85 g x 6"`, `"1 kg x 3"`, `"7 Pieces x 2"`, `"150 ml"`, `"1 ltr"`, `"1 pc (approx 500 g)"`. Anything it can't read (`"1 Combo"`, `"1 Large"`) becomes one pack with a *check quantity* flag, never a guess.

The pack count is the fewest packs that cover the suggested quantity, capped at Swiggy's per-order limit. If the cap stops it short, the line says so.

Over budget, the cart:
1. drops optional items (garnishes) first;
2. then switches lines to their cheapest option, with a flag saying what it was before;
3. then, if it's still over, says by how much.

Carts under Instamart's ₹99 minimum get flagged.

**A bug a screenshot caught.** My first end-to-end UI test had a ₹200 budget. The cart "fit" by switching 500 g of Greek yogurt to *one* 400 g tub of dahi, because that product allows one per order. Every unit test passed; the picture was obviously wrong. The fix: a budget swap now prefers an option that actually covers the quantity (two 400 g tubs of curd for ₹104).

## Honesty rules

- **A failed search isn't "not sold".** If the rate limit cuts searches short, those items show as *not checked*, not *not found on Instamart*.
- **The address never leaves one object.** `InstamartCaller` adds the address to each request; it isn't in notes, logs, evidence or fixtures.
- **Your usual items are used to rank, and never stored.** The test fixture for them is synthetic.
- **The app stops at the first 429.** Swiggy's docs ask for backoff, not retry loops. A rate limit at connect time gives a one-line message, not a traceback.

## Adding to your cart, with a confirmation

The first version stopped at a priced list: you opened the Swiggy app and added everything yourself. Adding to the cart is the obvious next step, and Instamart has a tool for it, `update_cart`. Its description has one catch: *"Supply the complete desired grocery item list… Omit a grocery item to remove it."* It doesn't add items, it **replaces the cart**. Call it with just the recipe and whatever was already in your cart disappears.

So adding to the cart takes four steps, and only one of them writes:

1. **Read.** "Add to my Instamart cart" calls `get_cart`, nothing else.
2. **Review.** The app merges the recipe into what's already there and shows you the result: each item as *new · ×1* or *already in cart · 1 → 2*, a warning where Swiggy's per-order limit stops short of what the recipe needs, and the items it will leave as they are. Nothing has changed yet.
3. **Confirm.** Only the Confirm button reaches the one write. The app reads the cart again first, and if it changed since your review (say you added something in the Swiggy app meanwhile), it stops and asks you to review again. Then `update_cart` gets the full merged list.
4. **Check.** It reads the cart once more and compares. Any quantity Swiggy didn't accept is listed, not hidden.

A 429 on the write itself means Swiggy refused it, so the app says the cart wasn't changed. A 429 on the check afterwards says the items were sent and asks you to look in the app. Writing code is its own small class, `CartWriter`, which can call exactly two tools, `get_cart` and `update_cart`. The search code still can't write at all, and `checkout` is refused everywhere.

![Add to cart: the review before anything changes (demo cart)](../img/ui_cart_review_demo.png)

![After Confirm: the cart was written and checked (demo cart)](../img/ui_cart_done_demo.png)

In demo mode the same flow runs against a pretend cart, and the page says so. I haven't yet run it against my real Instamart cart, because Swiggy's rate limit came back before I could. That test is next: one cheap item, added and then removed.

## The rate limit shaped everything

Swiggy's limit applies to the whole account, across all four servers. After Plan My Night's 164-call run, even the Instamart handshake got 429 for most of a day. So:

- Recipe Cart costs roughly 2 + N calls per dish (address, usual items, one search per ingredient), with N capped at 10.
- A **demo mode** (`RECIPE_CART_REPLAY=1`) serves recorded, scrubbed Instamart results. The UI, the screenshots and all three end-to-end UI checks run without a login.
- The live eval runs 10 dishes and stops at the first 429.

## The app

![Recipe Cart's first screen: hero illustration and three "how it works" cards](../img/ui_home_demo.png)

A Streamlit page:
- a header with a hand-drawn grocery bag, and three one-tap example dishes;
- before the first search, three illustrated "how it works" cards; they give way to the cart once there is one;
- total, product count and budget tiles, with a budget bar;
- **"Where the money goes"**: one bar split by category (vegetables & fruit, dairy, grains & dal, eggs & meat, pantry), with every amount in the legend;
- one card per product, with Instamart's own product photo (or a small drawing of the ingredient when there's no photo) and a coloured square linking it to its category in the bar. Badges are amber for information such as a swap, red for something to check;
- chips for items not found and pantry items skipped;
- an **"Add to my Instamart cart"** button, with a review and a Confirm button (next section);
- a footer with the call count and *"Nothing is added to your Swiggy cart unless you confirm."*

All the art is about 25 flat SVG drawings in one Python file (`app/art.py`): onion, tomato, paneer, a bowl of curd, a sack of rice, a jar for anything ground or pasted, and so on. Each ingredient name maps to a drawing with a small set of rules. The product type wins over what's in its name, so "ginger garlic paste" gets the jar, not a ginger root. Every icon looks the same on every phone, which emoji don't.

The product photos come from the `imageUrl` Instamart returns with each pack size. The original images are 26–300 KB PNGs, but Swiggy's image server resizes on request: asking for a 96 px version returns about 1.7 KB of WebP. A ten-item cart adds roughly 17 KB. Each photo sits as a background layer over the drawing, so if it fails to load you see the onion drawing instead of a broken image. URLs are accepted only from Swiggy's image host, so search data can't inject anything else into the page.

I ran two design-critique passes. The first found that the hero pushed the cart below the fold, and that a correct cart looked broken because every flag was red. The second found that the page had no real imagery, relying on emoji that render differently on each phone, and nothing visual about the cart as a whole. Both rounds are fixed. The spend bar uses a colour palette that was checked with a colour-blindness validator, and because some of its colours are light, every amount is also printed as text.

## Testing

- **245 unit and integration tests**, all on recorded data. They cover pack parsing, matching, the budget steps, the dish step with a fake Groq, the caller (address injection, 429 stop, write tools refused), the cart writer (merge, per-order caps, a cart that changed after review, a 429 before and after the write), the pipeline with a fake Instamart, and the page through Streamlit's AppTest.
- **4 end-to-end UI checks** in Chromium against the real app: the first screen shows its illustrated steps, a typed list becomes a priced cart with product photos, a tight budget forces a flagged swap, and add-to-cart goes through review and confirm. The add-to-cart check uses a pretend cart; automated tests never write to a real one. They check what a person would see, and save the screenshots in this post.

## Live results

Swiggy's rate limit finally cleared just after midnight, and I ran the 10-dish eval twice: once to find problems, once after fixing them. Groq wrote every ingredient list.

**Run 1** built a cart for all 10 dishes. The median was 3.7 seconds, with 8 to 12 Swiggy calls per dish. Reading the carts line by line showed what the four recorded searches had never tested:

- "onion" picked **Spring Onion With Flower**, which was cheaper per pack than a 1 kg bag of onions. "tomato" picked a green, unripe tomato.
- "lemon juice" picked **7UP Nimbooz**, and "corn" picked a peri-peri snack.
- "green chili" found nothing, because Instamart spells it *chilli*. "garlic cloves", "heavy cream" and "curd (plain yogurt)" also found nothing, because the extra words had to appear in the product name.
- "chili powder" and "garam masala powder" went into the cart, because the pantry list said *chilli powder* and *garam masala*.
- Coriander appeared twice, once for the curry and once as a garnish, so it was bought twice.

Each of these became a failing test first, using searches recorded during the run, and then a rule:
- Spring onion, green tomato, Malabar spinach, "peri" and "salted" are excluded unless you ask for them, and combo packs are skipped.
- Spellings are normalised (chili → chilli).
- Descriptor words like *cloves*, *heavy*, *cooked* and *dried* no longer have to match, and a name in brackets counts as a name.
- Grams and millilitres count as the same thing when working out how many packs to buy.
- Pantry checks ignore *powder*, *seeds* and *ground*.
- An ingredient listed twice becomes one line.

**Run 2**, with the same 10 dishes:

| | Run 1 | Run 2 |
|---|---|---|
| Carts with products | 10/10 | 10/10 |
| Median time | 3.7 s | 3.7 s |
| Swiggy calls per dish | 8–12 | 7–12 |
| Onion | Spring onion ✗ | Onion (Pyaz) 1 kg, ₹58 ✓ |
| Tomato | Green tomato ✗ | Hybrid Tomato 500 g, ₹20 ✓ |
| Green chili | not found | Green Chilli 100 g, ₹9 ✓ |
| Paneer butter masala, under ₹600 | ₹246, 2 items missing | ₹565 of ₹600, nothing missing |

Run 2 also found two new mistakes, and they're the best argument for reading every cart. "fresh cream (optional)" matched a **NIVEA face cream** that was sold in 50 ml and listed as a "Face Cream", and "peanuts" matched a namkeen snack. Both now have tests and exclusions: face, moisturiser, lotion, skin, hair and the like. A grocery matcher apparently needs a list of things that aren't food.

Some items are still honestly missing: fresh coriander leaves, mint, chicken, pav buns and moong dal. They didn't appear in search results this run, and the app says "not found" rather than guessing. In the masala omelette, "coriander" still picks coriander *seeds*: the request doesn't say whether it means leaves or spice, so I left it as a known gap.

![Recipe Cart, live: a ₹200 budget forces a swap to Amul Masti Dahi, flagged](../img/ui_flow2_live.png)

Both UI flows also passed against live Instamart. The screenshot above is the tight-budget flow: Milky Mist Greek yogurt cost ₹230 for 500 g, so the app switched to Amul Masti Dahi at ₹74 and said so. The total was ₹115 of ₹200, from 4 Swiggy calls in 4.2 seconds.

## What's still rough

- **Matching is still rules plus a growing list of exceptions.** It now has 15 recorded searches, from staples to the odd ones, but every new dish can turn up a new kind of wrong product. The fix is to keep reading carts.
- **Ambiguous names stay ambiguous.** "Coriander" can mean leaves or seeds, and only the recipe knows which.
- **Quantities are suggestions.** The recipe book is my own guesses at home quantities, and Groq's are shakier.
- **No checkout, by design.** The app can fill your cart after a confirm; paying stays in the Swiggy app.
- **Groq's free tier allows 100 requests a day per model.** Fine for one person; the recipe book covers the rest.

## What I'd tell someone starting on Swiggy's MCP stack

Start with **one server and a question you can answer for sure**. Spend your AI budget on the step that's genuinely language: dish → ingredients. Spend your engineering on the step that's genuinely messy: search results. Make every number traceable to a tool result. And look at screenshots: the worst bug this week passed every unit test.

*Code: the `recipe_cart/` package. Powered by Instamart.*
