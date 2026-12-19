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
