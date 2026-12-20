## Design Critique: Recipe Cart page (Streamlit, demo data)

### Overall Impression
Warm and trustworthy: real prices, clear totals, honest flags, a visible "nothing is ordered" promise.
Biggest opportunity: the hero and demo notice take ~40% of the first screen, pushing the cart (the payoff) below the fold.

### Usability
| Finding | Severity | Recommendation |
|---|---|---|
| Cart appears below the fold after "Build my cart" | 🟡 Moderate | Compact hero (smaller padding, one-line tagline); demo notice as a slim strip |
| Informational "switched to cheaper option" shown in error red, next to a real warning | 🟡 Moderate | Two badge tones: amber for info (swap, usual), red only for problems (quantity unchecked, capped) |
| Example chips run immediately (good), but don't show the budget part of the example | 🟢 Minor | Keep; the dish field fills with the full text |
| "0.0s" in demo footer | 🟢 Minor | Fine; real runs show real time |

### Visual Hierarchy
- **What draws the eye first**: the green hero, then the saffron circle. The circle is clipped at the corner and reads as an accident.
- **Reading flow**: hero → input → chips → toggle → button → result title → tiles → lines. Correct order.
- **Emphasis**: the cart total tile and prices are rightly the boldest numbers.

### Consistency
| Element | Issue | Recommendation |
|---|---|---|
| Badges | Same red for info and problems | Split into `info` / `warn` tones |
| Hero decoration | Clipped circle unlike the rounded cards elsewhere | Replace with a contained round emblem |

### Accessibility
- **Color contrast**: muted text #6B7A72 on #FBF7F0 ≈ 4.4:1, borderline for 12 px uppercase labels → darken to #56655D (≈ 5.6:1).
- **Touch targets**: chips and the primary button are ≥ 44 px tall. Pass.
- **Text readability**: body 16 px, line height fine; emoji icons are decorative (`aria-hidden`).

### What Works Well
- Product cards: ingredient → product → pack × count → price reads in one glance.
- The budget tile + bar makes "will this fit?" instant.
- Not found / skipped as chips keeps the cart clean but honest.

### Priority Recommendations
1. **Compact the hero** so the cart lands on screen after building.
2. **Two badge tones** so a correct cart doesn't look broken.
3. **Darken muted text** for small labels.

Applied in the same commit as this note.

---

## Design Critique, round 2: graphics (live screenshots, Dec 20)

### Overall Impression
The page works and reads clearly, but it has no imagery: emoji stand in for icons, so the page looks like a form until a cart appears, and nothing shows the cart as a whole.

### Usability
| Finding | Severity | Recommendation |
|---|---|---|
| First screen is only a form; nothing explains what happens | 🟡 Moderate | Three illustrated "how it works" cards, shown only before the first run |
| No overview of where the money goes | 🟡 Moderate | One tall segmented bar by grocery category, with a legend that carries every amount |
| Hero step pills duplicate the new cards | 🟢 Minor | Remove the pills |

### Consistency
| Element | Issue | Recommendation |
|---|---|---|
| Ingredient icons | Emoji render differently per platform; some missing (🫚, 🫛 on older Android) | One flat SVG set drawn in the page palette |
| Emblem | Emoji pot | SVG pot in the brand green |

### Accessibility
- Spend bar colours: reference palette slots 1–5, validated (CVD ΔE ≥ 11.8, normal-vision ΔE ≥ 20.5). Four slots are under 3:1 on white, so every amount is in the legend as text, the bar has an `aria-label`, and each block has a tooltip.
- Illustrations are decorative (`aria-hidden`); the ingredient name is always printed next to them.

### Priority Recommendations (applied)
1. **SVG illustration set + hero basket** (`app/art.py`).
2. **"Where the money goes" bar**, with a category square on each line to link the two.
3. **Illustrated empty state**; pills removed; demo banner updated to the 14 recorded staples.
