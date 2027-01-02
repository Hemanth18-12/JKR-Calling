"""Exclude unfilled form examples from public business information, including old snapshots."""
import re
from urllib.parse import unquote_plus

_EXAMPLE = re.compile(
    r"\b(?:your verified clinic address|actual nearby landmark|example phone number|sample business address)\b",
    re.IGNORECASE,
)


def contains_example(value: object) -> bool:
    if isinstance(value, dict):
        return any(contains_example(k) or contains_example(v) for k, v in value.items())
    if isinstance(value, list):
        return any(map(contains_example, value))
    if not isinstance(value, str):
        return False
    return bool(_EXAMPLE.search(" ".join(unquote_plus(value).split())))


def public_profile(profile: dict) -> dict:
    """Drop affected entries only. Never infer a different branch from a bad address."""
    if not contains_example(profile):
        return profile
    clean = {k: v for k, v in profile.items() if k not in ("facts", "branches") and not contains_example(v)}
    clean["facts"] = {k: v for k, v in (profile.get("facts") or {}).items()
                      if not contains_example(k) and not contains_example(v)}
    clean["branches"] = []
    for branch in profile.get("branches") or []:
        valid = {k: v for k, v in branch.items() if not contains_example(v)}
        if not valid.get("address") or not valid.get("name"):
            valid.pop("maps_url", None)
            valid.pop("address", None)
        clean["branches"].append(valid)
    return clean
