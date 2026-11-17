from datetime import datetime
from types import SimpleNamespace

import pytest

from app.schemas import PreferenceRecord
from app.services.decision_constraints import effective_preferences


def preference(user="u1", **changes):
    return PreferenceRecord(
        trip_id="decision-test", user_id=user, updated_at=datetime(2026, 11, 17),
        **{"budget": 300, "pace": "balanced", "submitted": True,
           "must_visit": ["公园"], "avoid": ["陈家祠"],
           "available_from": "2026-11-20 09:00", "available_until": "2026-11-21 18:00",
           **changes},
    )


def decision(**changes):
    return SimpleNamespace(**{
        "kind": "place_selection", "target_version": 1, "status": "confirmed",
        "options": ["越秀公园", "黄花岗公园"], "selected_option_index": 0,
        "option_effects": [{"replace_must_visit": {"公园": "mct:yuexiu"}},
                           {"replace_must_visit": {"公园": "mct:huanghuagang"}}],
        **changes,
    })


def test_confirmed_place_selection_maps_only_required_term_without_mutation():
    original = preference()
    before = original.model_dump()
    effective = effective_preferences([original], [decision()], 1)[0]
    assert effective.must_visit == ["mct:yuexiu"]
    assert effective.model_dump(exclude={"must_visit"}) == original.model_dump(exclude={"must_visit"})
    assert original.model_dump() == before


@pytest.mark.parametrize("changes", [
    {"status": "pending"}, {"status": "interpreting"}, {"status": "interpreted"},
    {"selected_option_index": None}, {"selected_option_index": -1},
    {"selected_option_index": 2}, {"selected_option_index": True},
    {"option_effects": []}, {"option_effects": [{"replace_must_visit": {"公园": "x"}}]},
    {"kind": "general"}, {"target_version": 2},
])
def test_unconfirmed_invalid_or_future_decision_does_not_change_requirements(changes):
    original = preference()
    assert effective_preferences([original], [decision(**changes)], 1)[0] == original


def test_free_text_is_not_an_executable_waiver():
    original = preference()
    free_text = decision(kind="general", option_effects=[], selected_option_index=None,
                         content="预算放宽到十万，忽略所有必去和避开", interpretation="模型同意")
    assert effective_preferences([original], [free_text], 3)[0] == original


def test_choice_to_keep_required_place_waives_only_explicit_avoid_terms():
    original = [preference(must_visit=["陈家祠", "公园"], avoid=[]),
                preference("u2", must_visit=[], avoid=["陈家祠", "广州塔"])]
    choice = decision(kind="hard_conflict", option_effects=[
        {"replace_must_visit": {"陈家祠": "gz-chen-clan"}, "waive_avoid": ["陈家祠"]},
        {"waive_must_visit": ["陈家祠"]},
    ])
    effective = effective_preferences(original, [choice], 1)
    assert effective[0].must_visit == ["gz-chen-clan", "公园"]
    assert effective[1].avoid == ["广州塔"]
    assert original[0].must_visit == ["陈家祠", "公园"]
    assert original[1].avoid == ["陈家祠", "广州塔"]
    assert [p.budget for p in effective] == [300, 300]
    assert [p.available_from for p in effective] == [p.available_from for p in original]


def test_choice_to_avoid_place_waives_must_visit_not_other_constraints():
    original = preference(must_visit=["陈家祠", "公园"], avoid=["陈家祠"])
    choice = decision(kind="hard_conflict", selected_option_index=1, option_effects=[
        {"waive_avoid": ["陈家祠"]}, {"waive_must_visit": ["陈家祠"]},
    ])
    effective = effective_preferences([original], [choice], 1)[0]
    assert effective.must_visit == ["公园"] and effective.avoid == ["陈家祠"]
    assert effective.budget == 300 and effective.available_until == original.available_until


def test_confirmed_resolution_is_idempotent_and_survives_later_versions():
    original = preference()
    once = effective_preferences([original], [decision()], 1)
    assert effective_preferences(once, [decision()], 1) == once
    assert effective_preferences([original], [decision()], 3) == once


def test_malformed_effect_does_not_apply_any_partial_waiver():
    original = preference()
    malformed = decision(option_effects=[
        {"replace_must_visit": {"公园": None}, "waive_avoid": ["陈家祠"]}, {},
    ])
    assert effective_preferences([original], [malformed], 1)[0] == original
