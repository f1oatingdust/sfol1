"""Nutrition uses the executed batch, including percentage-based marinade."""
import pytest

from sfol.engine import execute_chain
from sfol.nutrition import estimate_nutrition
from sfol.scoring import evaluate_recipe


@pytest.mark.parametrize("targets", [[], ["pork"]])
def test_marinade_mass_and_sodium(targets):
    calls = [dict(symbol="Marinate", ingredients=targets, params={"salt_pct": 1.0})]
    for grams in (100, 200):
        score, result = evaluate_recipe("测试", ["pork"], calls, "qingchao",
                                        profile={}, masses={"pork": grams})
        actual = score.nutrition
        a = result.entities["pork"].assay
        assert actual["breakdown"][-1]["sodium_mg"] == pytest.approx(471.6 * grams / 200)
        assert actual["protein_g"] == pytest.approx(a.protein_g * grams / 100, abs=.05)
        assert actual["sodium_mg"] == pytest.approx((a.sodium_mg + 235.8) * grams / 100, abs=.05)


def test_multiple_batches_and_default_salt():
    keys = ["beef", "pork"]
    result = execute_chain(keys, [], masses={"beef": 125, "pork": 75})
    report = estimate_nutrition(keys, [{"symbol": "Marinate"}], entities=result.entities)
    assert report.breakdown[-1]["sodium_mg"] == 377.3
    explicit = estimate_nutrition(keys, [{"symbol": "Marinate", "ingredients": ["beef"]}],
                                  entities=result.entities)
    assert explicit.breakdown[-1]["sodium_mg"] == 235.8


def test_skipped_marinade_does_not_add_salt():
    report, result = evaluate_recipe("测试", ["pork"], [dict(symbol="Marinate", params={"salt_pct": -1})],
                                     "qingchao", profile={})
    assert result.traces[0].skipped
    assert report.nutrition == estimate_nutrition(["pork"], []).as_dict()
