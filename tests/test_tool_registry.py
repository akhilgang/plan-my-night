from core import tool_registry as reg


def test_counts_match_docs():
    # docs reference: Food 20, Instamart 16, Dineout 11, Scenes 15
    assert reg.counts() == {"food": 20, "instamart": 16, "dineout": 11, "scenes": 15}
    assert len(reg.REGISTRY) == 62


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
                    "create_address", "delete_address", "flush_food_cart", "clear_cart"}
    for t in reg.REGISTRY:
        if t.name in brief_writes:
            assert t.access == "write" and t.role == "gate", t


def test_unknown_tool_fails_closed():
    assert reg.is_write("food", "some_new_tool")
    assert not reg.is_write("food", "search_restaurants")
