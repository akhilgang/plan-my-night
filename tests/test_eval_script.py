"""The live eval must stop at the first rate-limited prompt instead of hammering Swiggy."""

from scripts.run_planner_eval import rate_limited


def test_rate_limited_spots_429_in_notes():
    assert rate_limited(["scenes: discover_events: Client error '429 Too Many Requests' for url ..."])
    assert rate_limited(["dineout: search_restaurants_dineout: HTTPStatusError: 429"])
    assert not rate_limited(["food: search_menu: Service down", "dineout: get_available_slots: ValueError: no payload"])
    assert not rate_limited([])
