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


async def test_live_cart_check_reads_without_writing_by_default(capsys):
    mod = load("live_cart_check")
    fake = FakeInstamart(cart=[{"spinId": "Z", "displayName": "Private thing", "quantity": 1}])
    assert await mod.check(fake, item="green chilli", write=False) == 0
    out = capsys.readouterr().out
    assert fake.writes == [] and "1 item" in out and ".cart.items[]" in out
    assert "Private thing" not in out and ADDRESS not in out      # never prints what's in the cart


async def test_live_cart_check_adds_one_item_when_asked(capsys):
    mod = load("live_cart_check")
    fake = FakeInstamart()
    assert await mod.check(fake, item="green chilli", write=True) == 0
    (sent,) = fake.writes
    assert len(sent["items"]) == 1 and sent["items"][0]["quantity"] == 1
    assert "added" in capsys.readouterr().out.lower()


async def test_live_cart_check_stops_on_rate_limit():
    mod = load("live_cart_check")
    assert await mod.check(FakeInstamart(rate_limit_after=1), item="green chilli", write=True) == 2
