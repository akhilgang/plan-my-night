"""Deterministic solver: time fit, distance, budget, ranking, nothing-fits cases."""

import datetime as dt

import pytest

from core import solver
from core.schemas import (BasketCategory, BasketLine, DealOption, DeliveryItem, DeliveryOption, EventOption,
                          MorningBasket, NightRequest, TableOption, TableSlot, TimeWindow)

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DAY = dt.date(2026, 12, 19)
CFG = {"max_dinner_distance_km": 2.0, "dinner_gap_before_event_min": 30, "dinner_gap_after_event_min": 15,
       "travel_buffer_min": 20, "dinner_duration_min": 90, "event_default_min": 120}
VENUE = (12.9719, 77.6412)


def at(h, m=0, day=DAY):
    return dt.datetime.combine(day, dt.time(h, m), IST)


def req(**kw):
    base = dict(date=DAY, area="Indiranagar", area_lat=VENUE[0], area_lng=VENUE[1], party_size=2, budget_inr=5000,
                vibe=["comedy"])
    return NightRequest(**{**base, **kw})


def event(eid="e1", start=at(20), end=at(21, 30), price=500, title="Comedy Night", lat=VENUE[0], lng=VENUE[1]):
    return EventOption(id=eid, show_id=f"s-{eid}", ticket_id="t", title=title, ticket_name="GA", venue="Hall",
                       lat=lat, lng=lng, start=start, end=end, price_per_person=price, sources=[f"scenes:{eid}"])


def table(rid="r1", slots=(at(18),), lat=12.9730, lng=77.6420, cost_for_two=1000, dist_area=0.5, deal=True):
    deals = [DealOption(item_id="d", title="20% off", is_free=False, booking_price=100, discount_pct=20)] if deal else []
    return TableOption(restaurant_id=rid, name=f"Resto {rid}", lat=lat, lng=lng, distance_km_from_area=dist_area,
                       cost_for_two=cost_for_two, slots=[TableSlot(time=t, slot_id=i, deals=deals) for i, t in enumerate(slots)],
                       sources=[f"dineout:{rid}"])


def dessert(rid="f1", price=150):
    return DeliveryOption(restaurant_id=rid, restaurant="Sweets", items=[DeliveryItem(menu_item_id="m", name="Brownie",
                          price=price, quantity=1)], est_total=price, eta_minutes=25, sources=[f"food:{rid}"])


def basket(total=300):
    line = BasketLine(spin_id="y", name="Greek Yogurt", unit_price=total, quantity=1, in_stock=True)
    cat = BasketCategory(chosen=line, in_stock=True)
    return MorningBasket(yogurt=cat, fruits=[], dark_chocolate=BasketCategory(chosen=None, in_stock=False), total=total,
                         meets_min_order=total >= 99, delivery_window=TimeWindow(start=dt.time(8), end=dt.time(9)),
                         sources=["instamart:1"])


def solve(r=None, events=None, tables=None, desserts=None, b="default", **kw):
    return solver.solve(r or req(), [event()] if events is None else events, [table()] if tables is None else tables,
                        [dessert()] if desserts is None else desserts, basket() if b == "default" else b, CFG, **kw)


# ----------------------------------------------------------------------------- time fit

def test_pre_event_dinner_slot_respects_gap():
    t = table(slots=(at(18), at(18, 30), at(19)))
    assert solver.pick_slot(t, event(start=at(20)), CFG).time == at(18)


def test_post_event_slot_when_no_pre():
    t = table(slots=(at(21, 10), at(21, 15), at(22)))
    assert solver.pick_slot(t, event(start=at(19), end=at(21)), CFG).time == at(21, 15)


def test_no_slot_fits():
    assert solver.pick_slot(table(slots=(at(19),)), event(start=at(20), end=at(21, 30)), CFG) is None


def test_event_without_end_uses_default():
    t = table(slots=(at(21, 50), at(22, 15)))
    assert solver.pick_slot(t, event(start=at(20), end=None), CFG).time == at(22, 15)   # 20:00 + 120 + 15


# ----------------------------------------------------------------------------- distance

def test_dinner_too_far_is_dropped():
    far = table(lat=12.9719, lng=77.6412 + 0.023)        # ~2.5 km east of the venue
    res = solve(tables=[far])
    assert res.plans[0].table is None and "no table fits" in res.plans[0].flags


def test_missing_coords_falls_back_and_flags():
    t = table(lat=None, lng=None, dist_area=1.2)
    km, est = solver.dinner_distance_km(t, event())
    assert (km, est) == (1.2, True)
    res = solve(tables=[t])
    assert res.plans[0].table is not None and "distance estimated" in res.plans[0].flags


# ----------------------------------------------------------------------------- budget + costs

def test_costs_and_total():
    p = solve().plans[0]
    by = {c.server: c for c in p.costs if c.server != "dineout"}
    assert by["scenes"].amount == 1000 and by["food"].amount == 150 and by["instamart"].amount == 300
    dine = [c for c in p.costs if c.server == "dineout"]
    assert sum(c.amount for c in dine) == 100 + 1000
    assert p.total == 1000 + 1100 + 150 + 300 and p.slack == 5000 - p.total
    assert all(c.sources for c in p.costs)


def test_odd_party_costs():
    p = solve(r=req(party_size=3, budget_inr=9000)).plans[0]
    assert next(c for c in p.costs if c.server == "scenes").amount == 1500
    food_est = next(c for c in p.costs if c.server == "dineout" and c.estimate)
    assert food_est.amount == 2000                       # cost_for_two × ceil(3/2)


def test_over_budget_drops_dessert_before_basket():
    # 1000 tickets + 1100 dinner + 300 basket = 2400; dessert 150 would make 2550
    p = solve(r=req(budget_inr=2450)).plans[0]
    assert p.dessert is None and p.basket is not None and "dessert dropped to fit budget" in p.flags
    assert p.total == 2400


def test_still_over_budget_gives_no_plan_over_budget():
    res = solve(r=req(budget_inr=1000))
    assert res.plans == [] and res.no_plan.reason == "over_budget"


def test_dinner_dropped_before_failing_budget():
    res = solve(r=req(budget_inr=1400))                  # 1000 + 300 fits, dinner doesn't
    p = res.plans[0]
    assert p.table is None and p.dessert is None and "dinner dropped to fit budget" in p.flags and p.total == 1300


# ----------------------------------------------------------------------------- ranking

def test_rank_travel_then_vibe():
    near, far = event("near", title="Jazz"), event("far", title="Comedy", lat=VENUE[0] + 0.01)
    t = table(lat=VENUE[0], lng=VENUE[1])
    res = solve(events=[far, near], tables=[t])
    assert [p.event.id for p in res.plans] == ["near", "far"]
    same = event("c", title="Comedy Club")
    res = solve(events=[event("j", title="Jazz"), same], tables=[t])
    assert res.plans[0].event.id == "c"


def test_vibe_scores_override_keywords():
    t = table(lat=VENUE[0], lng=VENUE[1])
    res = solve(events=[event("a", title="Comedy"), event("b", title="Other")], tables=[t],
                vibe_scores={"a": 0.0, "b": 1.0})
    assert res.plans[0].event.id == "b"


def test_complete_plan_beats_shorter_travel_without_dinner():
    good = event("good", lat=VENUE[0] + 0.005)
    bad = event("bad", start=at(18), end=at(23))         # no slot fits around it
    res = solve(events=[bad, good], tables=[table(slots=(at(18), at(18, 15)))])
    assert res.plans[0].event.id == "good" and res.plans[0].table is not None


def test_top3_distinct_events():
    evs = [event(f"e{i}") for i in range(5)]
    res = solve(events=evs, tables=[table("a"), table("b")])
    assert len(res.plans) == 3 and len({p.event.id for p in res.plans}) == 3


# ----------------------------------------------------------------------------- nothing fits

def test_no_events_gives_plan_without_event():
    res = solve(events=[], tables=[table(slots=(at(20),))])
    p = res.plans[0]
    assert p.event is None and p.table is not None and "no event found" in p.flags


def test_no_events_and_nothing_else_fits_is_no_plan():
    res = solve(r=req(budget_inr=100), events=[])
    assert res.plans == [] and res.no_plan.reason == "no_events"


def test_no_basket_gives_no_plan_no_basket():
    res = solve(b=None)
    assert res.plans == [] and res.no_plan.reason == "no_basket"


def test_want_dinner_false_has_no_dinner_and_no_flag():
    p = solve(r=req(want_dinner=False)).plans[0]
    assert p.table is None and "no table fits" not in p.flags


def test_basket_below_minimum_is_flagged():
    p = solve(b=basket(total=80)).plans[0]
    assert "basket below ₹99 minimum" in p.flags


# ----------------------------------------------------------------------------- timeline

def test_timeline_order_and_breakfast_next_morning():
    p = solve().plans[0]
    kinds = [i.kind for i in p.timeline]
    assert kinds == ["dinner", "event", "dessert", "breakfast"]
    assert p.timeline[2].start == at(21, 50)            # event end 21:30 + 20 min travel
    assert p.timeline[3].start == at(8, day=DAY + dt.timedelta(days=1))
    assert [i.server for i in p.timeline] == ["dineout", "scenes", "food", "instamart"]


def test_post_event_dinner_dessert_after_dinner():
    t = table(slots=(at(21, 45),))
    p = solve(tables=[t]).plans[0]
    assert [i.kind for i in p.timeline][:3] == ["event", "dinner", "dessert"]
    assert p.timeline[2].start == at(21, 45) + dt.timedelta(minutes=90 + 20)


@pytest.mark.parametrize("deal,label", [(True, "booking"), (False, "no deal")])
def test_dinner_cost_labels(deal, label):
    p = solve(tables=[table(deal=deal)]).plans[0]
    assert any(label in c.label.lower() for c in p.costs if c.server == "dineout")


def test_closer_event_ranks_first():
    t_near = table("a", lat=VENUE[0], lng=VENUE[1])
    far_ev = event("far", lat=VENUE[0] + 0.045)                       # ~5 km from the area
    t_far = table("b", lat=VENUE[0] + 0.045, lng=VENUE[1])           # dinner right at that venue
    res = solve(events=[far_ev, event("near")], tables=[t_far, t_near])
    assert [p.event.id for p in res.plans] == ["near", "far"]
    assert res.plans[1].event_km == pytest.approx(5.0, abs=0.1) and res.plans[1].travel_km == 0


# ----------------------------------------------------------------------------- review fixes

def test_event_without_coords_ignores_tables_found_near_another_venue():
    ev = event(lat=None, lng=None)
    other = table("other", lat=None, lng=None, dist_area=0.8).model_copy(update={"search_origin": "12.93,77.62"})
    res = solve(events=[ev], tables=[other])
    assert res.plans[0].table is None and "no table fits" in res.plans[0].flags
    near_area = table("area", lat=None, lng=None, dist_area=0.8)
    res = solve(events=[ev], tables=[near_area])
    assert res.plans[0].table.restaurant_id == "area" and "distance estimated" in res.plans[0].flags


def test_vibe_beats_a_small_travel_difference():
    t = table(lat=VENUE[0], lng=VENUE[1])
    near_jazz, comedy = event("j", title="Jazz"), event("c", title="Comedy Club", lat=VENUE[0] + 0.0027)
    res = solve(events=[near_jazz, comedy], tables=[t])
    assert res.plans[0].event.id == "c"


# ----------------------------------------------------------------------------- event optional

def test_event_over_budget_falls_back_to_dinner_plan():
    res = solve(r=req(budget_inr=3000), events=[event(price=5000)], tables=[table(slots=(at(20),))])
    p = res.plans[0]
    assert p.event is None and p.table.restaurant_id == "r1" and p.dessert is not None
    assert "no event fits" in p.flags and p.total <= 3000
    assert [t.kind for t in p.timeline] == ["dinner", "dessert", "breakfast"]
    dinner, dessert_item = p.timeline[0], p.timeline[1]
    assert dessert_item.start == dinner.end + dt.timedelta(minutes=20)


def test_event_plans_win_when_one_fits():
    res = solve(events=[event()], tables=[table()])
    assert all(p.event is not None for p in res.plans)


def test_want_event_false_plans_without_event():
    res = solve(r=req(want_event=False), events=[event()], tables=[table(slots=(at(20),))])
    p = res.plans[0]
    assert p.event is None and "no event fits" not in p.flags and "no event found" not in p.flags


def test_eventless_dinner_slot_nearest_default_time_in_window():
    t = table(slots=(at(12), at(19, 30), at(21)))
    res = solve(r=req(want_event=False), events=[], tables=[t])
    assert res.plans[0].slot.time == at(19, 30)


def test_eventless_ignores_tables_measured_from_a_venue():
    far = table(lat=None, lng=None).model_copy(update={"search_origin": "12.93,77.62"})
    res = solve(r=req(want_event=False), events=[], tables=[far])
    assert res.plans == []   # no comparable table, and a no-event fallback needs dinner


def test_eventless_plans_use_distinct_restaurants():
    res = solve(r=req(want_event=False), events=[], tables=[table("a", slots=(at(20),)), table("b", slots=(at(20),))])
    assert [p.table.restaurant_id for p in res.plans] == ["a", "b"]


# ----------------------------------------------------------------------------- deferred minors

def test_unknown_distance_is_flagged_unknown_not_estimated():
    t = table(lat=None, lng=None, dist_area=None)
    p = solve(tables=[t]).plans[0]
    assert p.table is not None and "distance unknown" in p.flags and "distance estimated" not in p.flags


def test_missing_cost_for_two_is_flagged():
    p = solve(tables=[table(cost_for_two=None)]).plans[0]
    assert p.table is not None and "dinner cost unknown" in p.flags


def test_booking_line_says_discount_is_not_counted():
    p = solve().plans[0]
    label = next(c.label for c in p.costs if c.server == "dineout")
    assert "booking fee" in label.lower() and "discount" in label.lower()


def test_party_of_five_costs():
    p = solve(r=req(party_size=5, budget_inr=20000)).plans[0]
    assert next(c for c in p.costs if c.server == "scenes").amount == 500 * 5
    assert next(c for c in p.costs if "cost for two" in c.label).amount == 1000 * 3
