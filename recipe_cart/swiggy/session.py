"""Pick the delivery address with Instamart's own get_addresses (one call per session)."""
from __future__ import annotations

from dataclasses import dataclass

from recipe_cart.swiggy.caller import InstamartCaller

_USER_CHOSEN = {"explicit_user_address", "user_selected_address"}


@dataclass(frozen=True)
class AddressChoice:
    address_id: str | None
    needs_confirmation: bool   # several saved addresses and Swiggy only ranked them


async def resolve_address(caller: InstamartCaller) -> AddressChoice:
    data = await caller.call("get_addresses", {}) or {}
    addresses = data.get("addresses") or []
    res = data.get("resolution") or {}
    aid = res.get("defaultAddressId") or next((a.get("id") for a in addresses if a.get("id")), None)
    needs = len(addresses) > 1 and res.get("resolutionSource") not in _USER_CHOSEN
    caller.address_id = aid
    return AddressChoice(aid, bool(aid) and needs)
