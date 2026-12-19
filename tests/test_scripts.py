import importlib.util
from pathlib import Path

from tests.fake_instamart import ADDRESS, FakeInstamart

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_eval_runs_dishes_and_reports():
    ev = load("run_cart_eval")
    rows = await ev.run_eval(FakeInstamart(), ["dal tadka for 2", "poha for 3"])
    assert len(rows) == 2
    text = ev.report(rows)
    assert "| dal tadka for 2 | recipe_book |" in text and ADDRESS not in text


async def test_eval_stops_at_first_rate_limit():
    ev = load("run_cart_eval")
    rows = await ev.run_eval(FakeInstamart(rate_limit_after=3), ev.DISHES)
    assert len(rows) == 1 and rows[0][1].rate_limited
    assert "Stopped at the rate limit" in ev.report(rows)


def test_cli_imports():
    assert callable(load("cart").main)
