"""Hydrators against scrubbed live fixtures: every number must come from the evidence."""

import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from core.evidence import Evidence
from core.hydrate import (
    hydrate_basket,
    hydrate_delivery,
    hydrate_events,
    hydrate_tables,
    inr,
    km,
    map_destination,
)
from core.schemas import (
    IST,
    BasketSelection,
    CategoryPick,
    DeliveryPick,
    DeliverySelection,
    DishPick,
    EventPick,
    EventSelection,
    NightRequest,
    TablePick,
    TableSelection,
    TimeWindow,
)

FX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent


def fx(name):
    return json.loads((FX / f"{name}.json").read_text())


def req(**kw):
    base = dict(date=dt.date(2026, 12, 19), area="Indiranagar", area_lat=12.9719, area_lng=77.6412,
                party_size=2, budget_inr=2500, time_window=TimeWindow(start=dt.time(18), end=dt.time(23, 59)))
    return NightRequest(**{**base, **kw})


# ------------------------------------------------------------------ parsing


@pytest.mark.parametrize("v,out", [("₹1000 for two", 1000), ({"units": "499", "nanos": 0}, 499),
                                   (328, 328), ("Starts at ₹1,999", 1999), (None, None), ("Free", None)])
def test_inr(v, out):
    assert inr(v) == out


def test_km_and_map():
    assert km("2 km") == 2.0 and km("300 m") == 0.3 and km(None) is None and km(1.5) == 1.5
    assert map_destination("https://x/?origin=1,2&destination=12.96,77.64") == (12.96, 77.64)
    assert map_destination(None) == (None, None) and map_destination("https://x/?destination=bad") == (None, None)


# ------------------------------------------------------------------ scenes


REQ_SHOW = None  # set below


def scenes_ev():
    ev = Evidence("scenes")
    ev.add("discover_events", {}, fx("scenes_discover"))
    ev.add("get_event_details", {}, fx("scenes_details"))
    ev.add("list_event_shows", {}, fx("scenes_shows"))
    return ev


def first_on_sale_show():
    for g in fx("scenes_shows")["eventShowListing"]["dateGroupedEventShow"]:
        for s in g["eventShow"]:
            if s["status"].endswith("ON_SALE") and s["tickets"]:
                return s
    raise AssertionError("fixture has no on-sale show")


def test_events_numbers_come_from_evidence():
    s = first_on_sale_show()
    t = s["tickets"][1]
    opts, rej = hydrate_events(EventSelection(picks=[EventPick(event_id=s["eventId"], show_id=s["id"], ticket_id=t["id"])]),
                               scenes_ev(), REQ_SHOW)
    assert rej == []
    o = opts[0]
    assert o.price_per_person == int(t["price"]["discountedPrice"]["units"])
    assert o.start == dt.datetime.fromtimestamp(s["show_time_unix"], tz=IST)
    assert o.start.utcoffset() == dt.timedelta(hours=5, minutes=30)   # UTC "07:00Z" shows as 12:30 IST
    assert o.lat and o.lng and o.title and o.sources


def test_events_reject_hallucinated_ids():
    s = first_on_sale_show()
    sel = EventSelection(picks=[EventPick(event_id=s["eventId"], show_id="999", ticket_id="1"),
                                EventPick(event_id=s["eventId"], show_id=s["id"], ticket_id="nope"),
                                EventPick(event_id="other", show_id=s["id"], ticket_id=s["tickets"][0]["id"])])
    opts, rej = hydrate_events(sel, scenes_ev())
    assert opts == [] and len(rej) == 3


def test_events_reject_wrong_date_or_window():
    s = first_on_sale_show()
    pick = EventSelection(picks=[EventPick(event_id=s["eventId"], show_id=s["id"], ticket_id=s["tickets"][0]["id"])])
    _, rej = hydrate_events(pick, scenes_ev(), req())                        # Dec 19 evening: show is Dec 20 noon
    assert "not on 2026-12-19" in rej[0]
    _, rej = hydrate_events(pick, scenes_ev(), REQ_SHOW.model_copy(update={"time_window": TimeWindow(start=dt.time(18))}))
    assert rej


def test_events_reject_not_on_sale():
    data = fx("scenes_shows")
    show = data["eventShowListing"]["dateGroupedEventShow"][1]["eventShow"][0]
    show["tickets"][0]["availableInventory"] = 0      # sold out
    ev = Evidence("scenes")
    ev.add("list_event_shows", {}, data)
    opts, rej = hydrate_events(EventSelection(picks=[EventPick(event_id=show["eventId"], show_id=show["id"],
                                                               ticket_id=show["tickets"][0]["id"])]), ev)
    assert opts == [] and "not on sale" in rej[0]


# ------------------------------------------------------------------ dineout


def dineout_ev():
    ev = Evidence("dineout")
    ev.add("search_restaurants_dineout", {}, fx("dineout_search"))
    ev.add("get_restaurant_details", {}, fx("dineout_details"))
    ev.add("get_available_slots", {}, fx("dineout_slots"))
    return ev


def test_tables_slots_window_and_coords():
    rid = fx("dineout_details")["restaurantId"]
    opts, rej = hydrate_tables(TableSelection(picks=[TablePick(restaurant_id=rid)]), dineout_ev(), req())
    assert rej == []
    o = opts[0]
    assert o.cost_for_two == 1000 and o.distance_km_from_area == 2.0
    assert (o.lat, o.lng) == map_destination(fx("dineout_details")["locationMapUrl"])
    assert o.slots and all(s.time.date() == dt.date(2026, 12, 19) and s.time.time() >= dt.time(18) for s in o.slots)
    assert any(d.is_free and d.booking_price == 0 for d in o.slots[0].deals)
    assert any(not d.is_free and d.booking_price > 0 for d in o.slots[0].deals)


def test_tables_no_slots_on_other_day_and_unknown_restaurant():
    rid = fx("dineout_details")["restaurantId"]
    opts, rej = hydrate_tables(TableSelection(picks=[TablePick(restaurant_id=rid), TablePick(restaurant_id="x")]),
                               dineout_ev(), req(date=dt.date(2027, 1, 30)))
    assert opts[0].slots == [] and rej == ["restaurant x"]


# ------------------------------------------------------------------ food


def food_ev():
    ev = Evidence("food")
    ev.add("search_restaurants", {}, fx("food_search_restaurants"))
    ev.add("search_menu", {}, fx("food_search_menu"))
    ev.add("get_restaurant_menu", {}, fx("food_menu"))
    return ev


def test_delivery_from_search_menu_and_menu():
    it = next(i for i in fx("food_search_menu")["items"] if i["inStock"])
    menu = fx("food_menu")
    mi = menu["categories"][0]["items"][0]
    sel = DeliverySelection(picks=[
        DeliveryPick(restaurant_id=it["restaurant_id"], items=[DishPick(menu_item_id=it["menu_item_id"])]),
        DeliveryPick(restaurant_id=menu["restaurant"]["id"], items=[DishPick(menu_item_id=mi["id"])]),
    ])
    opts, rej = hydrate_delivery(sel, food_ev(), req(party_size=3))
    assert rej == []
    assert opts[0].items[0].price == it["price"] and opts[0].items[0].quantity == 2   # 3 people -> 2 desserts
    assert opts[0].est_total == it["price"] * 2 and opts[0].eta_minutes == it["deliveryTimeMinutes"]
    assert opts[1].items[0].price == mi["price"] and opts[1].eta_minutes == menu["restaurant"]["deliveryTime"]


def test_delivery_rejects_item_from_wrong_restaurant():
    it = fx("food_search_menu")["items"][0]
    sel = DeliverySelection(picks=[DeliveryPick(restaurant_id="not-it", items=[DishPick(menu_item_id=it["menu_item_id"])])])
    opts, rej = hydrate_delivery(sel, food_ev(), req())
    assert opts == [] and len(rej) == 1


# ------------------------------------------------------------------ instamart


def im_ev():
    ev = Evidence("instamart")
    ev.add("your_go_to_items", {}, fx("im_goto_synthetic"))
    for q in ["yogurt", "banana", "apple", "dark_chocolate"]:
        ev.add("search_products", {"query": q}, fx(f"im_search_{q}"))
    return ev


def spin(name, i=0, in_stock=True):
    ps = [p for p in fx(f"im_search_{name}")["products"]
          if p["variations"][0]["isInStockAndAvailable"] == in_stock]
    return ps[i]["variations"][0]


CFG = yaml.safe_load((ROOT / "config" / "morning_basket.yaml").read_text())


def test_basket_totals_from_offer_prices():
    y, b, a, c = spin("yogurt"), spin("banana"), spin("apple"), spin("dark_chocolate", 1)
    sel = BasketSelection(yogurt=CategoryPick(chosen_spin_id=y["spinId"], alternate_spin_id=spin("yogurt", 1)["spinId"]),
                          fruits=[CategoryPick(chosen_spin_id=b["spinId"]), CategoryPick(chosen_spin_id=a["spinId"])],
                          dark_chocolate=CategoryPick(chosen_spin_id=c["spinId"]))
    basket, rej = hydrate_basket(sel, im_ev(), req(), CFG)
    assert rej == []
    expected = sum(line.chosen.unit_price * line.chosen.quantity
                   for line in [basket.yogurt, basket.dark_chocolate, *basket.fruits])
    assert basket.total == expected and basket.meets_min_order and basket.schedulable is False
    assert basket.yogurt.chosen.unit_price == y["price"]["offerPrice"]
    assert basket.dark_chocolate.chosen.quantity == 1        # 0.5/person x 2 -> 1


def test_basket_tops_up_with_fruit_and_flags_missing():
    b = spin("banana")
    sel = BasketSelection(yogurt=CategoryPick(), fruits=[CategoryPick(chosen_spin_id=b["spinId"])],
                          dark_chocolate=CategoryPick(chosen_spin_id="hallucinated"))
    basket, rej = hydrate_basket(sel, im_ev(), req(party_size=1), CFG)
    assert rej == ["spinId hallucinated"]
    assert not basket.yogurt.in_stock and "No yogurt" in basket.yogurt.note
    assert not basket.dark_chocolate.in_stock
    assert basket.meets_min_order and basket.total >= 99 and "Added to reach" in basket.top_up_note


def test_basket_cannot_reach_minimum_without_fruit():
    sel = BasketSelection(yogurt=CategoryPick(), fruits=[], dark_chocolate=CategoryPick())
    basket, _ = hydrate_basket(sel, im_ev(), req(), CFG)
    assert basket.total == 0 and not basket.meets_min_order


def test_basket_out_of_stock_choice_falls_back_to_alternate():
    data = fx("im_search_yogurt")
    v0 = data["products"][0]["variations"][0]
    v0["isInStockAndAvailable"] = False
    ev = Evidence("instamart")
    ev.add("search_products", {}, data)
    alt = data["products"][1]["variations"][0]
    sel = BasketSelection(yogurt=CategoryPick(chosen_spin_id=v0["spinId"], alternate_spin_id=alt["spinId"]),
                          fruits=[], dark_chocolate=CategoryPick())
    basket, _ = hydrate_basket(sel, ev, req(), CFG)
    assert basket.yogurt.chosen.spin_id == alt["spinId"] and basket.yogurt.alternate is None


REQ_SHOW = req(date=dt.date(2026, 12, 20), time_window=TimeWindow(start=dt.time(9), end=dt.time(23)))


def test_hydrate_tables_keeps_slots_without_deals():
    import datetime as dt
    from core import hydrate
    from core.evidence import Evidence
    from core.schemas import NightRequest, TablePick, TableSelection, TimeWindow
    ev = Evidence("dineout")
    ev.add("search_restaurants_dineout", {}, {"restaurants": [{"id": "9", "name": "X", "distance": "1 km"}]})
    t = int(dt.datetime(2026, 12, 19, 19, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))).timestamp())
    ev.add("get_available_slots", {}, {"restaurantId": "9", "slots": [
        {"reservationTime": str(t), "slotId": 7, "availableInventory": 4, "deals": []}]})
    r = NightRequest(date=dt.date(2026, 12, 19), area="Indiranagar", area_lat=12.97, area_lng=77.64, party_size=2,
                     budget_inr=2000, time_window=TimeWindow(start=dt.time(18), end=dt.time(23)))
    opts, rej = hydrate.hydrate_tables(TableSelection(picks=[TablePick(restaurant_id="9")]), ev, r)
    assert rej == [] and len(opts[0].slots) == 1 and opts[0].slots[0].deals == []
