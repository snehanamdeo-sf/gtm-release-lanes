import datetime as dt

import pytest

from salesify.policy import Lane, PolicyError, classify_update, normalize_domain, normalize_name, validate_changes

OPEN = {"stage": "Discovery", "amount": 100_000.0, "close_date": "2026-12-18"}


TODAY = dt.date(2026, 12, 4)


def lane(diff, record=OPEN):
    return classify_update("opportunity", record, diff, today=TODAY).lane


def test_next_step_is_auto():
    assert lane({"next_step": {"before": "a", "after": "b"}}) == Lane.AUTO


def test_close_date_inside_quarter_is_auto_across_quarter_needs_approval():
    assert lane({"close_date": {"before": "2026-12-18", "after": "2026-12-30"}}) == Lane.AUTO
    assert lane({"close_date": {"before": "2026-12-18", "after": "2027-01-05"}}) == Lane.APPROVAL


@pytest.mark.parametrize(
    "after,expected",
    [(109_000.0, Lane.AUTO), (111_000.0, Lane.APPROVAL), (60_000.0, Lane.APPROVAL)],
)
def test_amount_threshold(after, expected):
    assert lane({"amount": {"before": 100_000.0, "after": after}}) == expected


def test_amount_absolute_cap_applies_even_under_ten_percent():
    big = {**OPEN, "amount": 1_000_000.0}
    assert lane({"amount": {"before": 1_000_000.0, "after": 1_030_000.0}}, big) == Lane.APPROVAL


def test_stage_rules():
    assert lane({"stage": {"before": "Discovery", "after": "Proposal"}}) == Lane.AUTO
    assert lane({"stage": {"before": "Discovery", "after": "Negotiation"}}) == Lane.APPROVAL
    assert lane({"stage": {"before": "Discovery", "after": "Qualification"}}) == Lane.APPROVAL
    assert lane({"stage": {"before": "Discovery", "after": "Closed Won"}}) == Lane.BLOCKED


def test_strictest_field_wins():
    diff = {
        "next_step": {"before": "a", "after": "b"},
        "stage": {"before": "Discovery", "after": "Closed Lost"},
    }
    assert lane(diff) == Lane.BLOCKED


def test_closed_deal_is_locked_even_for_hygiene_fields():
    closed = {**OPEN, "stage": "Closed Won"}
    assert lane({"next_step": {"before": "", "after": "x"}}, closed) == Lane.BLOCKED


def test_validation_rejects_unknown_fields_and_bad_values():
    with pytest.raises(PolicyError, match="not writable"):
        validate_changes("opportunity", {"probability": 50})
    with pytest.raises(PolicyError, match="ISO date"):
        validate_changes("opportunity", {"close_date": "next friday"})
    with pytest.raises(PolicyError, match="must be a number"):
        validate_changes("opportunity", {"amount": "100k"})
    with pytest.raises(PolicyError, match="unknown object"):
        validate_changes("lead", {"x": 1})


def test_normalizers():
    assert normalize_domain("https://www.Northwind.com/about") == "northwind.com"
    assert normalize_name("Acme Robotics, Inc.") == normalize_name("acme robotics")


def test_back_dated_close_date_needs_approval_even_inside_quarter():
    assert lane({"close_date": {"before": "2026-12-18", "after": "2026-11-20"}}) == Lane.APPROVAL
