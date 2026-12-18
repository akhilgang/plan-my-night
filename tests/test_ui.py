"""Pure HTML helpers for the Streamlit page."""

from app.ui import cost_bar_html, pills_html, timeline_html
from tests.test_solver import req, solve


def plan():
    return solve().plans[0]


def test_timeline_has_blocks_and_tomorrow_marker():
    h = timeline_html(plan())
    assert "Comedy Night" in h and "Resto r1" in h and "Tomorrow 8:00 AM" in h
    assert h.count('class="tl-block') == 2 and 'class="tl-pin' in h       # event + dinner blocks, dessert pin


def test_timeline_escapes_names():
    p = plan()
    p.event.title = "<script>x</script>"
    assert "<script>" not in timeline_html(p)


def test_cost_bar_segments_sum_to_total_share():
    p = plan()
    h = cost_bar_html(p)
    import re
    widths = [float(w) for w in re.findall(r"width:([\d.]+)%", h)]
    assert abs(sum(widths) - 100 * p.total / p.budget) < 0.5
    assert "Event" in h and "Breakfast" in h


def test_pills_show_request():
    h = pills_html(req(vibe=["stand-up comedy"]))
    assert "Indiranagar" in h and "Sat 19 Dec" in h and "2 people" in h and "₹5,000" in h and "stand-up comedy" in h
