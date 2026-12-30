"""Synthetic public facts only. No real businesses, messages, or lookups."""
import pytest
from pydantic import ValidationError

from app.modules.agents.schemas import AgentVersionUpdate


BRANCH = {
    "name": "North", "address": "12 Fixture Road", "area": "North",
    "maps_url": "https://www.google.com/maps/place/Fixture",
}


def validate(**fields):
    profile = {"business_type": "physical", "category": "Other", "timezone": "Asia/Kolkata", **fields}
    update = AgentVersionUpdate(escalation_policy={"dynamic_greeting": True, "business_profile": profile})
    assert update.escalation_policy["dynamic_greeting"] is True
    return update.escalation_policy["business_profile"]


@pytest.mark.parametrize(("category", "model", "fact"), [
    ("Hospital or clinic", "clinic", "Departments"),
    ("Retail or clothing", "physical", "Brands"),
    ("Education", "multiple", "Courses"),
    ("Real estate", "hybrid", "Units"),
    ("Online seller", "online", "Variants"),
    ("Home services", "home", "Service areas"),
])
def test_category_facts_are_optional_and_do_not_require_an_address(category, model, fact):
    result = validate(category=category, business_type=model, facts={fact: "Fixture"})
    assert result["facts"] == {fact: "Fixture"}
    assert result["branches"] == []


def test_distinct_branches_and_dated_offer():
    result = validate(branches=[BRANCH, dict(BRANCH, name="South", maps_url="https://maps.app.goo.gl/sample")],
                      offer="10% off", offer_expires="2027-01-01")
    assert result["branches"][1]["name"] == "South"
    assert result["offer_expires"] == "2027-01-01"


@pytest.mark.parametrize("fields", [
    {"branches": [BRANCH, dict(BRANCH, name=" north ")]},
    {"branches": [BRANCH], "business_type": "online"},
    {"branches": [dict(BRANCH, latitude=1)]},
    {"branches": [dict(BRANCH, latitude=91, longitude=0)]},
    {"branches": [dict(BRANCH, address=" ")]},
    {"offer": "20% off"},
    {"offer": "20% off", "offer_expires": "2027-02-30"},
    {"offer_expires": "2027-11-22"},
    {"timezone": "../Etc/UTC"},
    {"phone": "private-extension"},
    {"website": "javascript:alert(1)"},
    {"facts": {"arbitrary": {"nested": "data"}}},
    {"token": "forbidden"},
])
def test_reject_invalid_profiles(fields):
    with pytest.raises(ValidationError):
        validate(**fields)


@pytest.mark.parametrize("link", [
    "https://www.google.com/maps2", "https://google.com/url?q=fixture",
    "https://maps.app.goo.gl.invalid/a", "https://example.com@maps.google.com/",
    "http://maps.google.com/", "https://maps.app.goo.gl/", "https://example.org/",
])
def test_reject_other_links(link):
    with pytest.raises(ValidationError):
        validate(branches=[dict(BRANCH, maps_url=link)])


def test_legacy_policy_unchanged():
    policy = {"dynamic_greeting": True}
    assert AgentVersionUpdate(escalation_policy=policy).escalation_policy == policy
