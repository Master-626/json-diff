"""Absolute tolerances are local, inclusive and independent of decimal context."""

from decimal import Decimal, Inexact, localcontext

import pytest

from json_diff.comparator import compare_json


@pytest.mark.parametrize(
    "old,new,bound",
    [
        (0.1, 0.1004, "0.0004"),
        (0.1, 0.1004, 0.001),
        (0.2, 0.3, Decimal("0.1")),
        (-0.1, 0.2, "0.3"),
        (1, 1.0, 0),
        (1, Decimal("1.01"), 0.01),
        (0.1, Decimal("0.10"), "0"),
        (0, Decimal("1e-400"), "1e-400"),
        (Decimal("1e400"), Decimal("1.1e400"), "1e399"),
        (10**50, 10**50 + 1, 1),
    ],
)
def test_tolerance_includes_boundary_in_both_directions(old, new, bound):
    assert compare_json(old, new, tolerances={"": bound}) == []
    assert compare_json(new, old, tolerances={"": bound}) == []


@pytest.mark.parametrize(
    "old,new,bound",
    [
        (0.1, 0.1004, "0.0003999999"),
        (Decimal("1.0000000000000000000000000000000000001"), 0, 1),
        (Decimal("1e400"), Decimal("-1e-400"), "1e400"),
        (Decimal("1e-400"), 0, "0"),
        (10**50, 10**50 + 2, 1),
    ],
)
def test_tolerance_never_rounds_a_difference_down_to_the_limit(old, new, bound):
    with localcontext() as context:
        context.prec = 2
        context.Emin = -2
        context.Emax = 2
        context.traps[Inexact] = True
        for a, b in ((old, new), (new, old)):
            diff = compare_json(a, b, tolerances={"": bound})[0]
            assert diff["type"] == "changed"
            assert diff["old_value"] is a
            assert diff["new_value"] is b


@pytest.mark.parametrize("other", [False, True, None, "1", [1], {"n": 1}])
def test_tolerance_does_not_coerce_non_numbers(other):
    assert compare_json(1, other, tolerances={"": 100}) == compare_json(1, other)
    assert compare_json(other, 1, tolerances={"": 100}) == compare_json(other, 1)


def test_scoped_tolerance_preserves_strict_types_and_non_numeric_changes_elsewhere():
    old = {"n": 1, "items": [{"n": 1, "active": True}, {"n": 1, "nested": {"n": 1}}]}
    new = {"n": 1.0, "items": [{"n": 1.0, "active": False}, {"n": 2, "nested": {"n": 2}}]}
    diffs = compare_json(old, new, tolerances={"/items/*/*": 1})
    assert [d["pointer"] for d in diffs] == ["/items/0/active", "/items/1/nested/n", "/n"]


def test_smallest_matching_tolerance_wins_in_either_order():
    old, new = {"a/b": [{"~": 0}, {"~": 1}]}, {"a/b": [{"~": 1}, {"~": 2}]}
    rules = [("/a~1b/*/~0", 2), ("/*/0/~0", "0.9")]
    for ordered in (rules, reversed(rules)):
        diffs = compare_json(old, new, tolerances=dict(ordered))
        assert [d["pointer"] for d in diffs] == ["/a~1b/0/~0"]


def test_wildcard_tolerance_keeps_old_report_pointer_for_reordered_match():
    old = [{"id": "a", "value": 0}, {"id": "b", "value": 1}]
    new = [{"id": "b", "value": 3}, {"id": "a", "value": 1}]
    with pytest.raises(ValueError, match=r"matched array \(root\)"):
        compare_json(old, new, match_by={"": "id"}, tolerances={"/0/value": 1})
    diffs = compare_json(old, new, match_by={"": "id"}, tolerances={"/*/value": 1})
    assert [(d["pointer"], d["path"]) for d in diffs] == [("/1/value", '[id="b"].value')]


@pytest.mark.parametrize(
    "bound", [-1, "-0.1", "NaN", "1__0", "", "inf", "noise", True, None, Decimal("sNaN")]
)
def test_invalid_tolerance_fails_even_if_path_absent(bound):
    with pytest.raises(ValueError, match="finite non-negative decimal"):
        compare_json({}, {}, tolerances={"/unused": bound})


@pytest.mark.parametrize("option", ["match_by", "tolerances"])
def test_rule_mappings_do_not_accept_bare_strings(option):
    with pytest.raises(ValueError, match=f"{option} must be a mapping"):
        compare_json({}, {}, **{option: "/key=value"})


@pytest.mark.parametrize("number", [float("inf"), Decimal("NaN")])
def test_tolerance_rejects_nonfinite_operands(number):
    with pytest.raises(ValueError, match="Non-finite"):
        compare_json(0, number, tolerances={"": 1})
