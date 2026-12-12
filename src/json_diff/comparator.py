"""Deterministic structural comparison of JSON values."""

import json
import math
import re
from decimal import MAX_EMAX, MIN_EMIN, ROUND_UP, Context, Decimal, InvalidOperation
from typing import Any, Dict, List, Mapping, Optional, TextIO, Tuple, Union

from .serialization import dumps_json

MAX_DEPTH = 200


class InvalidJSON(ValueError):
    """Input would be lossy or is not standard JSON."""


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidJSON("Duplicate object key: {!r}".format(key))
        result[key] = value
    return result


def _constant(value):
    raise InvalidJSON("Non-finite number is not valid JSON: {}".format(value))


def _float(value):
    result = float(value)
    if not math.isfinite(result):
        raise InvalidJSON("Number is outside the finite float range: {}".format(value))
    return result


def _decimal(value):
    try:
        result = Decimal(value)
    except InvalidOperation as error:
        raise InvalidJSON(
            "Number is outside the supported decimal range: {}".format(value)
        ) from error
    # Decimal construction is exact and does not use context precision, but an
    # unsupported exponent can return NaN if the caller disabled its trap.
    if not result.is_finite():
        raise InvalidJSON("Number is outside the supported decimal range: {}".format(value))
    return result


def load_json_stream(stream: TextIO, *, exact_decimals: bool = False) -> Any:
    """Read strict JSON; optionally decode decimal/exponent tokens as Decimal.

    The default retains the legacy binary-float API. Exact mode avoids rounding,
    overflow and underflow within Decimal's supported exponent range. Integer
    tokens remain integers. Duplicate keys and non-finite tokens are rejected.
    A single leading U+FEFF (UTF-8 BOM) is ignored so stdin matches file input.
    """
    text = stream.read()
    if isinstance(text, str) and text.startswith("\ufeff"):
        text = text[1:]
    value = json.loads(
        text,
        object_pairs_hook=_object,
        parse_constant=_constant,
        parse_float=_decimal if exact_decimals else _float,
    )
    # Bound traversal/serialization depth even if the platform decoder accepts
    # deeper input. Walking iteratively avoids spending another recursion stack.
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, (dict, list)):
            if depth > MAX_DEPTH:
                raise InvalidJSON("Document nesting exceeds {} containers.".format(MAX_DEPTH))
            children = current.values() if isinstance(current, dict) else current
            stack.extend(
                (child, depth + 1) for child in children if isinstance(child, (dict, list))
            )
    return value


def load_json(file_path: str, *, exact_decimals: bool = False) -> Any:
    """Read a UTF-8 JSON file. A leading UTF-8 BOM is accepted."""
    with open(file_path, "r", encoding="utf-8-sig") as stream:
        return load_json_stream(stream, exact_decimals=exact_decimals)


def _require_string_list(name, value):
    """Return a list of strings. A bare string is not treated as one entry.

    Iterating ``ignore_fields="id"`` would hide the keys ``i`` and ``d``.
    Iterating ``ignore_paths="//"`` would apply the empty-key pointer ``/``
    twice and hide a real change at that key.
    """
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        raise ValueError(
            "{} must be a list of strings, not a {}.".format(name, type(value).__name__)
        )
    return list(value)


def _non_finite(value):
    """Raise when a visited value contains NaN or an infinity.

    Ignored subtrees are not scanned. Containers are walked iteratively so a
    self-referential value cannot hang the check.
    """
    stack = [value]
    seen = set()
    while stack:
        current = stack.pop()
        if isinstance(current, float):
            if not math.isfinite(current):
                raise ValueError("Non-finite number is not valid JSON")
        elif isinstance(current, Decimal) and not Decimal.is_finite(current):
            raise ValueError("Non-finite Decimal is not valid JSON")
        elif isinstance(current, (dict, list)):
            marker = id(current)
            if marker in seen:
                continue
            seen.add(marker)
            stack.extend(current.values() if isinstance(current, dict) else current)


def _pattern(path: str, name: str) -> Tuple[str, ...]:
    if path == "":
        return ()
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"~(?![01])", path):
        raise ValueError(
            "{} paths must be JSON Pointers (for example /meta/request_id); "
            "escape '~' as '~0' and '/' as '~1'.".format(name)
        )
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))


def _matches(pattern, parts):
    return len(parts) == len(pattern) and all(
        expected == "*" or actual == expected for actual, expected in zip(parts, pattern)
    )


def _rule_items(name, rules):
    if rules is None:
        return ()
    if not isinstance(rules, Mapping):
        raise ValueError(f"{name} must be a mapping keyed by JSON Pointer patterns.")
    return rules.items()


def _pointer(parts: Tuple[str, ...]) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")


def _child_path(path: str, key: str) -> str:
    if _IDENTIFIER.fullmatch(key):
        return "{}.{}".format(path, key) if path else key
    return "{}[{}]".format(path, json.dumps(key, ensure_ascii=True))


def _index_array(array, key, side, parts):
    location = "{} document {}".format(side, _pointer(parts) or "(root)")
    if not isinstance(array, list):
        raise ValueError(f"{location}: expected an array, got {type(array).__name__}")
    indexes = {}
    for index, item in enumerate(array):
        if not isinstance(item, dict):
            raise ValueError(f"{location} index {index}: expected an object, got {item!r}")
        if key not in item:
            raise ValueError(f"{location} index {index}: missing key {key!r}")
        value = item[key]
        if type(value) not in (str, int):
            raise ValueError(
                f"{location} index {index}: key {key!r} must be a string or integer, got {value!r}"
            )
        if value in indexes:
            raise ValueError(
                f"{location} index {index}: duplicate {key!r} value {value!r} "
                f"(first at index {indexes[value]})"
            )
        indexes[value] = index
    return indexes


def _keyed_arrays(document, side, rules):
    """Validate each side independently, including one-sided or ignored subtrees."""
    arrays = {}

    def collect(node, parts, pattern, key):
        if len(parts) == len(pattern):
            if parts in arrays and arrays[parts][0] != key:
                raise ValueError(
                    f"{side} document {_pointer(parts)}: conflicting match keys "
                    f"{arrays[parts][0]!r} and {key!r}"
                )
            arrays[parts] = key, _index_array(node, key, side, parts)
            return
        if isinstance(node, dict):
            children = node.items()
        elif isinstance(node, list):
            children = ((str(i), item) for i, item in enumerate(node))
        else:
            return
        segment = pattern[len(parts)]
        for name, child in children:
            if segment == "*" or name == segment:
                collect(child, parts + (name,), pattern, key)

    for pattern, key in rules:
        collect(document, (), pattern, key)
    return arrays


def _validate_element_patterns(array_paths, option, patterns):
    """Require a wildcard immediately below each matched array a pattern enters."""
    for pattern in patterns:
        for parts in array_paths:
            index = len(parts)
            if len(pattern) <= index or pattern[index] == "*":
                continue
            if _matches(pattern[:index], parts):
                raise ValueError(
                    f"{option} pattern {_pointer(pattern)!r} uses literal index {pattern[index]!r} "
                    f"in matched array {_pointer(parts) or '(root)'}. Positions have no stable "
                    "meaning when matching by key, so use '*' for the element index."
                )


def _array_pairs(old, new, old_parts, new_parts, left, right):
    """Yield old index, new index and display suffix in stable document order."""
    if left is None and right is None:
        for i in range(max(len(old), len(new))):
            yield i if i < len(old) else None, i if i < len(new) else None, f"[{i}]"
        return

    # A literal index below a reordered parent may select only one side.
    key = (left or right)[0]
    if left and right and left[0] != right[0]:
        raise ValueError(
            f"Conflicting match keys at {_pointer(old_parts)} and {_pointer(new_parts)}"
        )
    old_indexes = left[1] if left else _index_array(old, key, "old", old_parts)
    new_indexes = right[1] if right else _index_array(new, key, "new", new_parts)
    label = key if _IDENTIFIER.fullmatch(key) else json.dumps(key)
    for value, index in old_indexes.items():
        yield index, new_indexes.get(value), f"[{label}={json.dumps(value)}]"
    for value, index in new_indexes.items():
        if value not in old_indexes:
            yield None, index, f"[{label}={json.dumps(value)}]"


_TOLERANCE_TOKEN = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def parse_tolerance(value) -> Decimal:
    """Parse an absolute bound without converting the input through float."""
    message = f"Expected a finite non-negative decimal tolerance, got {value!r}."
    if isinstance(value, str) and not _TOLERANCE_TOKEN.fullmatch(value):
        raise ValueError(message)
    if isinstance(value, float):
        value = str(value)
    if type(value) not in (str, int, Decimal):
        raise ValueError(message)
    try:
        bound = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(message) from error
    if not bound.is_finite() or bound < 0:
        raise ValueError(message)
    return bound


def _within_tolerance(old, new, bound):
    _non_finite(old)
    _non_finite(new)
    a = Decimal(str(old)) if isinstance(old, float) else Decimal(old)
    b = Decimal(str(new)) if isinstance(new, float) else Decimal(new)
    if not bound:
        return a == b
    # Round the magnitude UP to the bound's precision. Since the bound itself
    # is representable, this preserves <= even just above it, without padding
    # widely separated exponents or relying on the caller's decimal context.
    limit = bound.as_tuple()
    precision = max(len(limit.digits), MIN_EMIN - limit.exponent + 1)
    context = Context(prec=precision, rounding=ROUND_UP, Emin=MIN_EMIN, Emax=MAX_EMAX, traps=[])
    return context.subtract(a, b).copy_abs() <= bound


def compare_json(
    obj1: Any,
    obj2: Any,
    path: str = "",
    ignore_fields: Optional[List[str]] = None,
    *,
    ignore_paths: Optional[List[str]] = None,
    ignore_added: bool = False,
    match_by: Optional[Mapping[str, str]] = None,
    tolerances: Optional[Mapping[str, Union[str, int, float, Decimal]]] = None,
) -> List[Dict]:
    """Compare JSON-compatible values (including Decimal) without modifying them.

    Object keys are sorted. By default arrays are compared by index, including tails.
    ``match_by`` maps pointer patterns to object keys identifying array elements.
    A selected array must have unique string or integer IDs, even when ignored.
    Matched and removed items use old indexes, even for added object keys.
    Only whole new array elements use the new document's indexes.
    These pointers are report coordinates. In ``ignore_paths`` and ``tolerances``,
    each keyed array's element segment must be ``*`` or comparison raises ValueError.
    ``tolerances`` maps pointer patterns to finite non-negative absolute bounds.
    The smallest matching bound applies, inclusively, across numeric types
    (except bool). Floats are converted using Decimal(str(value)).
    ``ignore_fields`` and ``ignore_paths`` must be lists of strings, not a
    single string. ``ignore_fields`` skips exact object-key names at every depth.
    ``ignore_paths`` uses JSON Pointer segments; a whole ``*`` segment matches
    one key or index. Ignoring a container skips its entire subtree.
    ``ignore_added`` omits keys and array elements that exist only in ``obj2``.
    Removals, edits and type changes are still reported. Inserting an element
    in the middle of an index-based array still changes later indexes.
    Non-finite floats and Decimals that would be compared or reported are
    rejected. Each difference contains path, pointer, type, old_value and new_value.
    The optional legacy ``path`` prefixes display paths only, not pointers.
    """
    ignored_fields = set(_require_string_list("ignore_fields", ignore_fields))
    patterns = [_pattern(p, "Ignore") for p in _require_string_list("ignore_paths", ignore_paths)]
    keys = []
    for pointer, key in _rule_items("match_by", match_by):
        if not isinstance(key, str) or not key:
            raise ValueError("match_by requires a non-empty string key.")
        keys.append((_pattern(pointer, "Match-by"), key))
    bounds = [
        (_pattern(p, "Tolerance"), parse_tolerance(value))
        for p, value in _rule_items("tolerances", tolerances)
    ]
    old_arrays = _keyed_arrays(obj1, "old", keys)
    new_arrays = _keyed_arrays(obj2, "new", keys)
    if keys and (patterns or bounds):
        # Check both documents before filtering. Sorting puts parents before descendants.
        array_paths = sorted(old_arrays.keys() | new_arrays.keys())
        _validate_element_patterns(array_paths, "--ignore-path", patterns)
        _validate_element_patterns(array_paths, "--tolerance", (p for p, _ in bounds))
    diffs = []
    missing = object()

    def emit(display, parts, kind, old, new):
        _non_finite(old)
        _non_finite(new)
        diffs.append(
            {
                "path": display or "root",
                "pointer": _pointer(parts),
                "type": kind,
                "old_value": old,
                "new_value": new,
            }
        )

    def visit(old, new, display, old_parts, new_parts):
        # An added object key still has its parent's old indexes. Only a new
        # array element lacks an old position and needs the full new pointer.
        parts = new_parts if old_parts is None else old_parts
        if any(_matches(pattern, parts) for pattern in patterns):
            return
        if old is missing:
            if not ignore_added:
                emit(display, parts, "added", None, new)
            return
        if new is missing:
            emit(display, parts, "removed", old, None)
            return
        if bounds and type(old) in (int, float, Decimal) and type(new) in (int, float, Decimal):
            bound = min((b for p, b in bounds if _matches(p, parts)), default=None)
            if bound is not None:
                if not _within_tolerance(old, new, bound):
                    emit(display, parts, "changed", old, new)
                return
        # Keep bool distinct from int and preserve the original type-strict API.
        if type(old) is not type(new):
            emit(display, parts, "changed", old, new)
        elif isinstance(old, dict):
            for key in sorted(old.keys() | new.keys()):
                if key in ignored_fields:
                    continue
                visit(
                    old.get(key, missing),
                    new.get(key, missing),
                    _child_path(display, key),
                    old_parts + (key,),
                    new_parts + (key,),
                )
        elif isinstance(old, list):
            for i, j, suffix in _array_pairs(
                old, new, old_parts, new_parts, old_arrays.get(old_parts), new_arrays.get(new_parts)
            ):
                visit(
                    old[i] if i is not None else missing,
                    new[j] if j is not None else missing,
                    display + suffix,
                    old_parts + (str(i),) if i is not None else None,
                    new_parts + (str(j),) if j is not None else None,
                )
        else:
            _non_finite(old)
            _non_finite(new)
            if old != new:
                emit(display, parts, "changed", old, new)

    visit(obj1, obj2, path, (), ())
    return diffs


def format_value(value: Any, max_len: Optional[int] = 50) -> str:
    """Display JSON literals, escaping control characters and preserving null."""
    text = dumps_json(value, sort_keys=True)
    if max_len is not None and len(text) > max_len:
        return text[:max_len] + "..."
    return text
