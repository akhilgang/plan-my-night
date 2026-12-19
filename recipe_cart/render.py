"""Plain-text view of a cart result (CLI and eval)."""
from __future__ import annotations

from recipe_cart.cart import _fmt

_SOURCE = {"groq": "ingredients suggested by Groq", "recipe_book": "ingredients from the recipe book",
           "typed": "your ingredient list"}


def render_text(r) -> str:
    out: list[str] = []
    p = r.proposal
    if r.request:
        out.append(f"{r.request.dish.capitalize()} for {r.request.servings} "
                   f"({_SOURCE[r.request.source]}; quantities are suggestions)")
    if p:
        out.append("")
        for l in p.lines:
            tags = (["your usual"] if l.product.go_to else []) + l.flags
            out.append(f"  {l.ingredient.name:<18} {l.product.name} — {l.product.pack_text} × {l.packs}"
                       f"  ₹{_fmt(l.line_total)}" + (f"  [{'; '.join(tags)}]" if tags else ""))
        if not p.lines:
            out.append("  (no products found)")
        out.append("")
        total = f"Total ₹{_fmt(p.total)}"
        if p.budget is not None:
            total = f"₹{_fmt(p.total)} of ₹{_fmt(p.budget)} budget"
        out.append(total)
        for label, items in (("Not found on Instamart", p.missing),
                             ("Dropped to fit the budget", p.dropped_optional),
                             ("Skipped (you probably have these)", p.skipped_pantry)):
            if items:
                out.append(f"{label}: " + ", ".join(i.name for i in items))
        out += [f"! {f}" for f in p.flags]
    if r.address_needs_confirmation:
        out.append("! Using Swiggy's first-ranked saved address; check it in the app before ordering")
    out += [f"- {n}" for n in r.notes]
    if r.request or p:
        out.append(f"{r.calls} Swiggy calls, {r.seconds:.1f}s. Nothing was added to your cart. Powered by Instamart.")
    return "\n".join(out)
