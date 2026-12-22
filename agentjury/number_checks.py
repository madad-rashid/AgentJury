"""Deterministic arithmetic checks on a document. No model, no network.

Three things are checked, and only when the text states them plainly:

  equations    ``4,500 × 17.5% ÷ 95% = 829``
  changes      ``45,000 → 49,500 (+10%)``, or a Markdown table row whose
               "Change" cell follows an old and a new figure
  totals       a Markdown table whose last row is labelled "Total"

Anything ambiguous is skipped. No mismatch means nothing checked was wrong; it
does not mean every figure is right. In particular, a figure worked out on the
wrong basis is not caught unless its calculation is written out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, DecimalException, localcontext

_SCALE = {"k": 3, "thousand": 3, "m": 6, "mn": 6, "million": 6, "bn": 9, "billion": 9}
_CURRENCY = r"(?:(?:[A-Z]{3}|US\$|[$£€])\s?)?"
_NUMBER = (r"[-−+]?" + _CURRENCY + r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d,]*\d)"
           r"(?:\s?%|\s?(?:thousand|million|billion|mn|bn|k|m)\b)?(?!\w)")
_OP = r"(?:\s*[×÷]\s*|\s*\*\s*|\s+[-−–+/x]\s+)"
_ABOUT = r"(?:about|approximately|approx\.?|around|roughly|~|≈)"
_EQUATION = re.compile(
    rf"(?<![\w.,/%])(?P<left>{_NUMBER}(?:{_OP}{_NUMBER}){{1,12}})\s*\)?\s*"
    rf"(?P<eq>=\s*{_ABOUT}?|≈)\s*(?P<right>{_NUMBER})")
_CHANGE = re.compile(
    rf"(?<![\w.,])(?P<old>{_NUMBER})\s*(?:→|->|to)\s*(?P<new>{_NUMBER})\s*"
    rf"\(\s*(?P<about>{_ABOUT})?\s*(?P<change>[-−+]?\d+(?:\.\d+)?\s?%)\s*\)")
_PARTS = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_OPERATOR = {"×": "*", "x": "*", "÷": "/", "−": "-", "–": "-"}


@dataclass
class Number:
    value: Decimal
    half_unit: Decimal   # half of the last displayed digit
    percent: bool
    rounded: bool        # shown with decimals or a k/m/bn suffix


@dataclass
class Mismatch:
    line: int
    kind: str
    quote: str
    stated: str
    expected: str


@dataclass
class Result:
    checked: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)


def parse_number(raw: str) -> Number | None:
    text = raw.strip()
    match = _PARTS.search(text)
    if match is None:
        return None
    digits = match.group().replace(",", "")
    tail = text[match.end():].strip().lower()
    percent = tail.startswith("%")
    exponent = -2 if percent else _SCALE.get(tail, 0)
    places = len(digits.partition(".")[2])
    value = Decimal(digits).scaleb(exponent)
    if text[0] in "-−":
        value = -value
    return Number(value, Decimal(5).scaleb(exponent - places - 1), percent, bool(places) or exponent > 0)


def _evaluate(values: list[Decimal], ops: list[str]) -> Decimal:
    values, ops = list(values), list(ops)
    index = 0
    while index < len(ops):
        if ops[index] in "*/":
            right = values.pop(index + 1)
            values[index] = values[index] * right if ops.pop(index) == "*" else values[index] / right
        else:
            index += 1
    total = values[0]
    for op, value in zip(ops, values[1:]):
        total = total + value if op == "+" else total - value
    return total


def _show(value: Decimal, like: Number) -> str:
    shown = f"{value * 100 if like.percent else value:,.2f}".rstrip("0").rstrip(".")
    return shown + "%" if like.percent else shown


def _equations(line: str, number: int, result: Result) -> None:
    for match in _EQUATION.finditer(line):
        before = line[: match.start()].rstrip().rstrip("(").rstrip()
        if before and before[-1] in "×÷*/+-−–^=":
            continue  # part of a longer expression
        if re.match(r"\s*[×÷*^]|\s+[-−–+/x]\s+[\d(]", line[match.end():]):
            continue
        tokens = re.split(rf"({_OP})(?={_NUMBER})", match["left"])
        stated = parse_number(match["right"])
        numbers = [n for n in map(parse_number, tokens[::2]) if n is not None]
        ops = [_OPERATOR.get(t.strip(), t.strip()) for t in tokens[1::2]]
        if stated is None or len(numbers) != len(ops) + 1:
            continue
        percents = [n.percent for n in numbers]
        if any(op in "+-" for op in ops) and any(percents) and not all(percents):
            continue  # "100 + 10%" is ambiguous
        values = [n.value for n in numbers]
        try:
            expected = _evaluate(values, ops)
            tolerance = stated.half_unit
            for index, item in enumerate(numbers):
                if item.rounded:
                    nudged = list(values)
                    nudged[index] += item.half_unit
                    tolerance += abs(_evaluate(nudged, ops) - expected)
        except DecimalException:
            continue  # for example a division by zero; the rest of the line is still checked
        if match["eq"].strip() != "=":
            tolerance = max(tolerance, abs(expected) / 100)
        result.checked += 1
        if abs(expected - stated.value) > tolerance:
            result.mismatches.append(Mismatch(number, "equation", match.group().strip(), match["right"].strip(),
                                              _show(expected, stated)))


def _percent_ok(old: Number, new: Number, change: Number, about: bool = False) -> tuple[bool, Decimal]:
    """Whether the size of the change matches, and the signed change."""
    expected = (new.value - old.value) / abs(old.value)
    tolerance = change.half_unit + sum((n.half_unit / abs(old.value) for n in (old, new) if n.rounded), Decimal(0))
    if about:
        tolerance = max(tolerance, Decimal("0.01"))
    return abs(abs(expected) - abs(change.value)) <= tolerance, expected


def _changes(line: str, number: int, result: Result) -> None:
    for match in _CHANGE.finditer(line):
        old, new, change = (parse_number(match[name]) for name in ("old", "new", "change"))
        if old is None or new is None or change is None or not old.value or old.percent or new.percent:
            continue
        ok, expected = _percent_ok(old, new, change, bool(match["about"]))
        if match["change"][0] in "+-−" and expected and change.value and (expected > 0) != (change.value > 0):
            ok = False
        result.checked += 1
        if not ok:
            result.mismatches.append(Mismatch(number, "change", match.group(), match["change"],
                                              _show(expected, change)))


def _cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [re.sub(r"[*_`]", "", cell).strip() for cell in re.split(r"(?<!\\)\|", inner)]


def _cell_number(cell: str) -> Number | None:
    """The one number in a cell, or None when the cell holds none or several."""
    if len(_PARTS.findall(cell)) != 1:
        return None
    match = re.search(_NUMBER, cell)
    number = parse_number(match.group()) if match else None
    if number is not None and re.fullmatch(r"\(.*\)", cell) and number.value > 0:
        number.value = -number.value  # accounting style
    return number


_BLANK = {"", "-", "–", "—", "−", "n/a"}
_NOT_ADDITIVE = re.compile(r"%|\bper\b|/|average|\bavg\b|rate|price|share|median|mean|ratio|margin|year|date", re.I)


_EARLIER = re.compile(r"\b(?:old|prior|previous|before|opening|baseline)\b", re.I)
_LATER = re.compile(r"\b(?:new|current|after|closing|revised|proposed)\b", re.I)


def _direction(first: str, second: str) -> int:
    """1 when the first column is the earlier figure, -1 when it is the later one, 0 when unclear."""
    years = [re.fullmatch(r"\D*((?:19|20)\d\d)\D*", name) for name in (first, second)]
    if all(years):
        a, b = (int(year[1]) for year in years)
        return (a < b) - (a > b)
    if _EARLIER.search(first) and _LATER.search(second) and not (_LATER.search(first) or _EARLIER.search(second)):
        return 1
    if _LATER.search(first) and _EARLIER.search(second) and not (_EARLIER.search(first) or _LATER.search(second)):
        return -1
    return 0


def _signed(cell: str) -> bool:
    text = cell.strip()
    return bool(text) and (text[0] in "+-−" or bool(re.fullmatch(r"\(.*\)", text)))


def _table_changes(header: list[str], number: int, cells: list[str], line: str, columns: list[int],
                   result: Result) -> None:
    for column in columns:
        if len(cells) <= column:
            continue
        old, new, change = (_cell_number(cells[i]) for i in (column - 2, column - 1, column))
        if old is None or new is None or change is None or old.percent or new.percent:
            continue
        # The headers may say which column is the earlier figure: years, or words such as old and new.
        direction = _direction(header[column - 2], header[column - 1]) if column < len(header) else 0
        earlier, later = (new, old) if direction < 0 else (old, new)
        if change.percent and not earlier.value:
            continue  # a percentage change from zero is undefined
        result.checked += 1
        if change.percent:
            ok, expected = _percent_ok(earlier, later, change)
            if not direction and later.value:
                # Unclear headers: tables disagree on which column is the base, so either is accepted.
                ok = ok or _percent_ok(later, earlier, change)[0]
        else:
            expected = later.value - earlier.value
            slack = change.half_unit + sum((n.half_unit for n in (old, new) if n.rounded), Decimal(0))
            ok = abs(abs(expected) - abs(change.value)) <= slack
        # The direction is judged only when it is clear and the change is written with a sign.
        if (ok and direction and _signed(cells[column]) and expected and change.value
                and (expected > 0) != (change.value > 0)):
            ok = False
        if not ok:
            result.mismatches.append(Mismatch(number, "table change", line.strip(), cells[column],
                                              _show(expected, change)))


def _table(rows: list[tuple[int, str]], result: Result) -> None:
    header = _cells(rows[0][1])
    body = [(number, _cells(line)) for number, line in rows[2:]]
    changes = [i for i, name in enumerate(header)
               if i >= 2 and re.search(r"\b(?:change|increase|variance)\b", name, re.I)]
    for (number, cells), (_, line) in zip(body, rows[2:]):
        _table_changes(header, number, cells, line, changes, result)

    totals = [i for i, (_, cells) in enumerate(body) if re.search(r"\b(?:sub-?)?total\b", cells[0], re.I)]
    if len(body) < 3 or totals != [len(body) - 1]:
        return  # subtotals, or a total that is not the last row
    number, total_cells = body[-1]
    for column in range(1, min(len(header), len(total_cells))):
        stated = _cell_number(total_cells[column])
        if stated is None or column in changes or _NOT_ADDITIVE.search(header[column]):
            continue
        values = [cells[column] if column < len(cells) else "" for _, cells in body[:-1]]
        parts = [_cell_number(value) for value in values if value.lower() not in _BLANK]
        if len(parts) < 2 or any(p is None or p.percent != stated.percent for p in parts):
            continue
        expected = sum((p.value for p in parts), Decimal(0))
        result.checked += 1
        if abs(expected - stated.value) > stated.half_unit + sum((p.half_unit for p in parts if p.rounded), Decimal(0)):
            result.mismatches.append(Mismatch(number, "total", f"{total_cells[0]}, column “{header[column]}”",
                                              total_cells[column], _show(expected, stated)))


def check(text: str) -> Result:
    result = Result()
    table: list[tuple[int, str]] = []
    fenced = False
    with localcontext() as context:
        context.prec = 40
        for number, line in enumerate([*text.splitlines(), ""], 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
            if not fenced and line.strip().startswith("|"):
                table.append((number, line))
            elif table:
                if len(table) > 2 and re.fullmatch(r"[\s|:\-]+", table[1][1]):
                    _table(table, result)
                table = []
            if fenced or len(line) > 20_000:
                continue
            for rule in (_equations, _changes):
                try:
                    rule(line, number, result)
                except DecimalException:
                    continue  # a number too large to work with
    result.mismatches.sort(key=lambda item: item.line)
    return result
