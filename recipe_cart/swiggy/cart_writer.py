"""Adding a priced cart to the user's real Instamart cart, behind a confirmation.

The only code in Recipe Cart that writes to Swiggy, and the only write it can make is
`update_cart`. Checkout, clearing the cart and payment stay refused.

`update_cart` replaces the whole cart ("supply the complete desired item list; omit an item
to remove it"), so adding means: read the cart, merge, write the full list, read it again.

    w = CartWriter(mcp); await w.start()
    plan = plan_add(await w.read(), proposal.lines)     # shown to the user to confirm
    result = await w.apply(plan)                          # only after they confirm

`apply` re-reads the cart first and stops if it changed since the plan was made, so what
the user confirmed is exactly what gets written. The address never leaves this object.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from recipe_cart.schemas import CartLine
from recipe_cart.swiggy.caller import InstamartCaller, is_rate_limit
from recipe_cart.swiggy.client import ToolNotAllowed
from recipe_cart.swiggy.session import resolve_address

SERVER = "instamart"
_TOOLS = {"get_cart": False, "update_cart": True}   # tool -> is a write
_QTY_KEYS = ("quantity", "cartQuantity", "qty", "count")
_NAME_KEYS = ("displayName", "itemName", "name", "productName")


@dataclass(frozen=True)
class CartItem:
    spin_id: str
    sku_id: str | None
    name: str
    quantity: int


@dataclass(frozen=True)
class Change:
    name: str
    spin_id: str
    before: int
    after: int
    capped: bool = False     # Swiggy's per-order limit stopped it short of what the recipe needs


@dataclass(frozen=True)
class AddPlan:
    current: tuple[CartItem, ...]    # the cart as read for the review
    final: tuple[CartItem, ...]      # the complete list update_cart will get
    changes: tuple[Change, ...]      # what the recipe adds or increases
    kept: tuple[CartItem, ...]       # already in the cart, untouched


@dataclass
class ApplyResult:
    ok: bool
    after: list[CartItem] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def read_cart_items(data: Any) -> list[CartItem]:
    """Every dict with a spinId and a quantity, wherever get_cart nests it."""
    out: list[CartItem] = []

    def walk(x):
        if isinstance(x, dict):
            qty = next((x[k] for k in _QTY_KEYS if isinstance(x.get(k), (int, float))), None)
            if isinstance(x.get("spinId"), str) and qty is not None:
                name = next((x[k] for k in _NAME_KEYS if isinstance(x.get(k), str)), x["spinId"])
                out.append(CartItem(x["spinId"], x.get("skuId"), name, int(qty)))
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)
    return out


def plan_add(current: list[CartItem], lines: list[CartLine]) -> AddPlan:
    final: dict[str, CartItem] = {i.spin_id: i for i in current}
    before = {i.spin_id: i.quantity for i in current}
    changes: dict[str, Change] = {}
    for l in lines:
        p = l.product
        have = final.get(p.spin_id)
        want = (have.quantity if have else 0) + l.packs
        after = min(want, p.max_quantity) if p.max_quantity else want
        final[p.spin_id] = CartItem(p.spin_id, p.sku_id or (have.sku_id if have else None), p.name, after)
        changes[p.spin_id] = Change(p.name, p.spin_id, before.get(p.spin_id, 0), after, after < want)
    kept = tuple(i for i in current if i.spin_id not in changes)
    return AddPlan(tuple(current), tuple(final.values()), tuple(changes.values()), kept)


def _key(items) -> list[tuple[str, int]]:
    return sorted((i.spin_id, i.quantity) for i in items)


class CartWriter:
    def __init__(self, mcp):
        self.mcp = mcp
        self._address: str | None = None
        self.notes: list[str] = []
        self.address_needs_confirmation = False
        self.calls = 0

    async def start(self) -> bool:
        caller = InstamartCaller(self.mcp)
        choice = await resolve_address(caller)
        self.calls += caller.calls
        self.notes += caller.notes
        self._address = choice.address_id
        self.address_needs_confirmation = choice.needs_confirmation
        return self._address is not None

    async def _call(self, tool: str, args: dict) -> Any:
        if tool not in _TOOLS:
            raise ToolNotAllowed(f"{SERVER}.{tool}: the cart writer may only read and update the cart")
        if tool == "update_cart":
            args = {**args, "selectedAddressId": self._address}
        self.calls += 1
        return await self.mcp.call(SERVER, tool, args, allow_write=_TOOLS[tool])

    async def read(self) -> list[CartItem] | None:
        if not self._address:
            return None
        try:
            return read_cart_items(await self._call("get_cart", {}))
        except Exception as e:  # noqa: BLE001
            self.notes.append("Swiggy rate limit (429) reading your cart" if is_rate_limit(e)
                              else f"Couldn't read your cart: {type(e).__name__}")
            return None

    async def apply(self, plan: AddPlan) -> ApplyResult:
        now = await self.read()
        if now is None:
            return ApplyResult(False, notes=[*self.notes, "Your Instamart cart was not changed."])
        if _key(now) != _key(plan.current):
            return ApplyResult(False, notes=["Your Instamart cart changed since you reviewed this. "
                                             "Nothing was added; review it again."])
        items = [{"spinId": i.spin_id, **({"skuId": i.sku_id} if i.sku_id else {}), "quantity": i.quantity}
                 for i in plan.final]
        try:
            await self._call("update_cart", {"items": items})
        except Exception as e:  # noqa: BLE001
            if is_rate_limit(e):
                return ApplyResult(False, notes=["Swiggy rate limit (429): your Instamart cart was not changed."])
            return ApplyResult(False, notes=[f"The update failed ({type(e).__name__}); check your Swiggy app "
                                             "to see what's in your cart."])
        after = await self.read()
        if after is None:
            return ApplyResult(False, notes=["The items were sent, but the check afterwards failed; "
                                             "check your Swiggy app to see what's in your cart."])
        got = {i.spin_id: i.quantity for i in after}
        problems = [f"{i.name}: asked for {i.quantity}, cart has {got.get(i.spin_id, 0)}"
                    for i in plan.final if got.get(i.spin_id, 0) != i.quantity]
        return ApplyResult(not problems, after, problems)


async def preview_add(mcp, lines: list[CartLine]) -> tuple[AddPlan | None, list[str]]:
    """Read the cart and work out the change, without writing anything."""
    w = CartWriter(mcp)
    if not await w.start():
        return None, w.notes or ["No saved Swiggy address, so there's no Instamart cart to add to."]
    current = await w.read()
    if current is None:
        return None, w.notes
    return plan_add(current, lines), w.notes


async def apply_add(mcp, plan: AddPlan) -> ApplyResult:
    """Write a plan the user has confirmed."""
    w = CartWriter(mcp)
    if not await w.start():
        return ApplyResult(False, notes=w.notes or ["No saved Swiggy address; your cart was not changed."])
    return await w.apply(plan)
