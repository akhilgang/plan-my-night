from recipe_cart.swiggy import registry as reg


def test_counts_match_docs():
    # docs reference: Food 20, Instamart 16, Dineout 11, Scenes 15 (= 62)
    # live tools/list on 2026-12-14 adds instamart.add_gift_pack_to_cart (= 63)
    assert reg.counts() == {"food": 20, "instamart": 17, "dineout": 11, "scenes": 15}
    assert len(reg.REGISTRY) == 63


def test_no_duplicates():
    keys = [(t.server, t.name) for t in reg.REGISTRY]
    assert len(keys) == len(set(keys))


def test_specialists_never_get_writes():
    for s in reg.SERVERS:
        for t in reg.tools_for(s, role="specialist"):
            assert t.access == "read", t


def test_all_brief_write_tools_are_gate_only():
    brief_writes = {"create_cart", "update_food_cart", "update_cart", "book_table", "create_event_cart",
                    "place_food_order", "place_event_order", "checkout", "confirm_order", "apply_food_coupon",
                    "create_address", "delete_address", "flush_food_cart", "clear_cart", "add_gift_pack_to_cart"}
    for t in reg.REGISTRY:
        if t.name in brief_writes:
            assert t.access == "write" and t.role == "gate", t


def test_unknown_tool_fails_closed():
    assert reg.is_write("food", "some_new_tool")
    assert not reg.is_write("food", "search_restaurants")


def test_registry_matches_live_snapshot_and_annotations():
    """docs/tools_snapshot.json is the live tools/list; the servers' readOnlyHint must agree with us."""
    import json
    from pathlib import Path

    snap = json.loads((Path(__file__).resolve().parent.parent / "docs" / "tools_snapshot.json").read_text())
    for server, data in snap["servers"].items():
        live = {t["name"]: t for t in data["tools"]}
        assert set(live) == {t.name for t in reg.tools_for(server)}, server
        for name, t in live.items():
            ro = (t.get("annotations") or {}).get("readOnlyHint")
            if ro is not None:
                assert (reg.get(server, name).access == "read") == ro, f"{server}.{name}"
