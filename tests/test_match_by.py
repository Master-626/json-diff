"""Array identity, validation, and pointers into reordered documents."""

from copy import deepcopy
from decimal import Decimal

import pytest

from json_diff.comparator import compare_json

CHANNELS = {"/channels": "id"}


def test_match_by_mixed_id_types_and_real_indexes():
    old = {"channels": [{"id": 1, "gain": 1}, {"id": "1", "gain": 2}, {"id": "gone"}]}
    new = {"channels": [{"id": "new"}, {"id": "1", "gain": 2}, {"id": 1, "gain": 3}]}
    snapshot = deepcopy((old, new))
    assert compare_json(old, {"channels": old["channels"][::-1]}, match_by=CHANNELS) == []
    diffs = compare_json(old, new, match_by=CHANNELS)
    assert diffs == [
        {
            "path": "channels[id=1].gain",
            "pointer": "/channels/0/gain",
            "type": "changed",
            "old_value": 1,
            "new_value": 3,
        },
        {
            "path": 'channels[id="gone"]',
            "pointer": "/channels/2",
            "type": "removed",
            "old_value": {"id": "gone"},
            "new_value": None,
        },
        {
            "path": 'channels[id="new"]',
            "pointer": "/channels/0",
            "type": "added",
            "old_value": None,
            "new_value": {"id": "new"},
        },
    ]
    assert compare_json(old, new, match_by=CHANNELS, ignore_added=True) == diffs[:2]
    assert (old, new) == snapshot


def test_nested_reorders_use_every_ancestor_index_from_the_reporting_document():
    old = [
        {"group": "a", "a/b": [{"id": "CH1", "gain": 1, "old": 2}, {"id": "CH2"}]},
        {"group": "b"},
    ]
    new = [
        {"group": "b"},
        {"group": "a", "a/b": [{"id": "CH3"}, {"id": "CH2"}, {"id": "CH1", "gain": 2, "x": 3}]},
    ]
    rules = {"/*/a~1b": "id", "": "group"}
    diffs = compare_json(old, new, path="root", match_by=rules)
    assert [(d["type"], d["pointer"]) for d in diffs] == [
        ("changed", "/0/a~1b/0/gain"),
        ("removed", "/0/a~1b/0/old"),
        ("added", "/0/a~1b/0/x"),
        ("added", "/1/a~1b/0"),
    ]
    assert diffs[0]["path"] == 'root[group="a"]["a/b"][id="CH1"].gain'
    assert diffs[3]["path"] == 'root[group="a"]["a/b"][id="CH3"]'
    with pytest.raises(ValueError, match=r"matched array \(root\)"):
        compare_json(old, new, match_by=rules, ignore_paths=[d["pointer"] for d in diffs])
    assert compare_json(old, new, match_by=rules, ignore_paths=["/*/a~1b/*"]) == []


def test_nested_matches_keep_old_indexes_for_added_fields_but_new_indexes_for_new_items():
    old = [{"g": "a", "rows": [{"id": 1, "data": {}}, {"id": 2}]}, {"g": "b"}]
    new = [
        {"g": "b"},
        {"g": "a", "rows": [{"id": 2}, {"id": 1, "data": {"x": 3}}, {"id": 4}]},
    ]
    rules = {"": "g", "/*/rows": "id"}
    diffs = compare_json(old, new, match_by=rules)
    assert [(d["path"], d["pointer"]) for d in diffs] == [
        ('[g="a"].rows[id=1].data.x', "/0/rows/0/data/x"),
        ('[g="a"].rows[id=4]', "/1/rows/2"),
    ]
    assert compare_json(old, new, match_by=rules, ignore_paths=["/*/rows/*/data/x"]) == diffs[1:]
    with pytest.raises(ValueError, match="matched array /0/rows"):
        compare_json(old, new, match_by=rules, ignore_paths=["/*/rows/2"])


def test_match_by_escapes_labels_and_matches_one_segment():
    rows = [{"k.1": '"\n', "x": 0}, {"k.1": "z"}]
    reordered = [rows[1], {"k.1": '"\n', "x": 1}]
    old = {"a~b": {"list": rows}, "other": {"deep": {"list": [1]}}}
    new = {"a~b": {"list": reordered}, "other": {"deep": {"list": [2]}}}
    diffs = compare_json(old, new, match_by={"/*/list": "k.1"})
    assert [d["pointer"] for d in diffs] == ["/a~0b/list/0/x", "/other/deep/list/0"]
    assert diffs[0]["path"] == r'["a~b"].list["k.1"="\"\n"].x'


def test_ignore_fields_and_pointer_filters_keep_identity_after_reordering():
    old = {"channels": [{"id": "CH1", "gain": 1, "noise": 1}, {"id": "CH2"}]}
    new = {"channels": [{"id": "CH2"}, {"id": "CH1", "gain": 2, "noise": 3}]}
    options = dict(match_by=CHANNELS, ignore_fields=["id", "noise"])
    assert compare_json(old, new, ignore_paths=["/channels/*/gain"], **options) == []
    assert [d["path"] for d in compare_json(old, new, **options)] == ['channels[id="CH1"].gain']
    for pattern in ("/channels/0/gain", "/channels/1/gain"):
        with pytest.raises(ValueError, match="matched array /channels"):
            compare_json(old, new, ignore_paths=[pattern], **options)


@pytest.mark.parametrize("pattern", ["/*/0", "/channels/9/absent", "/channels/name", "/channels/"])
def test_literal_segments_fail_even_in_empty_or_ignored_arrays(pattern):
    doc = {"channels": []}
    with pytest.raises(ValueError) as exc:
        compare_json(doc, doc, match_by=CHANNELS, ignore_paths=["/channels", pattern])
    assert pattern in str(exc.value)
    assert "matched array /channels" in str(exc.value)
    assert "use '*'" in str(exc.value)


@pytest.mark.parametrize("side", ["old", "new"])
def test_tolerance_checks_one_sided_arrays_with_escaped_and_wildcard_prefixes(side):
    doc = {"groups": [{"a/b~": []}]}
    docs = (doc, {}) if side == "old" else ({}, doc)
    pattern = "/groups/*/a~1b~0/0/value"
    with pytest.raises(ValueError) as exc:
        compare_json(
            *docs,
            match_by={"/groups/*/a~1b~0": "id"},
            tolerances={pattern: 1},
            ignore_fields=["groups"],
            ignore_added=True,
        )
    assert pattern in str(exc.value)
    assert "matched array /groups/0/a~1b~0" in str(exc.value)
    assert "use '*'" in str(exc.value)


def test_only_resolved_matched_arrays_require_wildcards_at_their_element_position():
    old = {"g": [{"items": [{"id": 1, "values": [1]}]}], "other": [{"items": [1]}]}
    new = {"g": [{"items": [{"id": 1, "values": [2]}]}], "other": [{"items": [2]}]}
    rules = {"/g/*/items": "id", "/absent": "id"}
    diffs = compare_json(
        old,
        new,
        match_by=rules,
        ignore_paths=["/other/*/items/0", "/absent/0"],
        tolerances={"/g/0/items/*/values/0": 1},
    )
    assert diffs == []
    for pattern in ("/g", "/g/0/items", "/g/*/items"):
        diffs = compare_json(
            old, new, match_by=rules, ignore_paths=[pattern], tolerances={pattern: 1}
        )
        assert [d["pointer"] for d in diffs] == ["/other/0/items/0"]


def test_both_sides_validate_ids_before_rejecting_a_literal_index():
    with pytest.raises(ValueError, match="new document /channels index 0: missing key"):
        compare_json(
            {"channels": []}, {"channels": [{}]}, match_by=CHANNELS, ignore_paths=["/channels/0"]
        )


@pytest.mark.parametrize("side", ["old", "new"])
@pytest.mark.parametrize(
    "bad,reason",
    [
        (0, "expected an object"),
        ([], "expected an object"),
        ({}, "missing key 'id'"),
        ({"id": False}, "string or integer"),
        ({"id": True}, "string or integer"),
        ({"id": 1.0}, "string or integer"),
        ({"id": Decimal("1")}, "string or integer"),
        ({"id": None}, "string or integer"),
        ({"id": []}, "string or integer"),
        ({"id": {}}, "string or integer"),
        ({"id": 1}, "duplicate 'id' value 1 (first at index 0)"),
    ],
)
def test_invalid_item_errors_identify_side_resolved_array_and_index(side, bad, reason):
    valid = {"groups": [{"channels": [{"id": 1}]}]}
    invalid = {"groups": [{"channels": [{"id": 1}, bad]}]}
    docs = (invalid, valid) if side == "old" else (valid, invalid)
    with pytest.raises(ValueError) as exc:
        compare_json(*docs, match_by={"/groups/*/channels": "id"}, ignore_added=True)
    assert f"{side} document /groups/0/channels index 1" in str(exc.value)
    assert reason in str(exc.value)


def test_optional_path_and_validation_in_one_sided_subtrees():
    assert compare_json({}, {}, match_by=CHANNELS) == []
    assert compare_json({"x": None}, {"x": None}, match_by={"/x/channels": "id"}) == []
    valid = {"channels": [{"id": "a"}]}
    assert compare_json({}, valid, match_by=CHANNELS)[0]["type"] == "added"
    assert compare_json(valid, {}, match_by=CHANNELS)[0]["type"] == "removed"
    assert compare_json({}, valid, match_by=CHANNELS, ignore_added=True) == []
    with pytest.raises(ValueError, match="new document /group/channels index 0"):
        compare_json(
            {},
            {"group": {"channels": [{}]}},
            match_by={"/group/channels": "id"},
            ignore_added=True,
        )
    with pytest.raises(ValueError, match="old document /channels index 0"):
        compare_json({"channels": [{}]}, {}, match_by=CHANNELS, ignore_paths=["/channels"])


@pytest.mark.parametrize("value", [None, {}, "text", True, 0])
def test_resolved_non_array_is_invalid_even_if_only_on_one_side(value):
    with pytest.raises(ValueError, match="new document /channels: expected an array"):
        compare_json({}, {"channels": value}, match_by=CHANNELS)
    with pytest.raises(ValueError, match="old document .*root.*expected an array"):
        compare_json(value, [], match_by={"": "id"})


@pytest.mark.parametrize("rule", [{"bad": "id"}, {"/bad~2": "id"}, {"": ""}, {"": 1}])
def test_match_by_checks_rules_before_traversal(rule):
    with pytest.raises(ValueError, match="JSON Pointers|non-empty string"):
        compare_json({}, {}, match_by=rule)


def test_conflicting_keys_for_one_array_are_rejected():
    with pytest.raises(ValueError, match="conflicting match keys"):
        compare_json({"channels": []}, {}, match_by={"/*": "id", "/channels": "name"})


def test_literal_array_rule_selected_on_only_one_side_applies_to_the_pair():
    rows = [{"id": 1, "other": "a"}, {"id": 2, "other": "b"}]
    old = [{"group": "a", "rows": rows}, {"group": "b"}]
    new = [{"group": "b"}, {"group": "a", "rows": rows[::-1]}]
    rules = {"": "group", "/0/rows": "id"}
    assert compare_json(old, new, match_by=rules) == []
    assert compare_json(new, old, match_by=rules) == []
    with pytest.raises(ValueError, match="Conflicting match keys"):
        compare_json(old, new, match_by={**rules, "/1/rows": "other"})
