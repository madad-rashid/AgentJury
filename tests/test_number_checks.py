"""Arithmetic checks flag plainly written mistakes and skip anything ambiguous."""

import pytest

from agentjury import cli
from agentjury.number_checks import check


@pytest.mark.parametrize("text", [
    "70 × 49,500 = 3,465,000",
    "4,500 × 17.5% ÷ 95% = 829",
    "about QAR 829 (4,500 × 17.5% ÷ 95% ≈ 830)",
    "49,500 + 195,000 = 244,500",
    "49,553 − 45,000 = QAR 4,553",
    "70 × QAR 49,500 = QAR 3.465m",
    "30 ÷ 120 = 25%",
    "40% + 60% = 100%",
    "45,000 → 49,500 (+10%)",
    "from QAR 90,000 to QAR 95,000 (+5.6%)",
    "100 to 80 (-20%)",
])
def test_correct_statements_pass(text):
    result = check(text)
    assert result.checked == 1 and result.mismatches == []


@pytest.mark.parametrize("text,expected", [
    ("70 × 49,500 = 3,565,000", "3,465,000"),
    ("2 + 3 × 4 = 20", "14"),
    ("200 × 5% = 11", "10"),
    ("30 ÷ 120 = 40%", "25%"),
    ("75,000 → 82,500 (+12%)", "10%"),
    ("100 to 80 (+20%)", "-20%"),
])
def test_wrong_statements_are_flagged_with_the_expected_figure(text, expected):
    result = check("Intro\n" + text)
    assert [(m.line, m.expected) for m in result.mismatches] == [(2, expected)]


@pytest.mark.parametrize("text", [
    "2 × (3 + 4) = 14",            # inner part of a longer expression
    "100 + 10% = 110",             # ambiguous percentage
    "2026-12-10 = release day",
    "AY 2027/28 = 5 programmes",
    "pages 5-10 = 6 pages",
    "x1 × 3 = 9",
    "5 ÷ 0 = 7",
    "```\n2 + 2 = 5\n```",
    "The royalty is QAR 1,365.",   # no calculation is written out
])
def test_ambiguous_or_unstated_figures_are_skipped(text):
    assert check(text).mismatches == []


def test_table_change_column_and_total_row():
    good = ("| Item | Old | New | Change |\n|---|---:|---:|---:|\n"
            "| A | QAR 45,000 | **QAR 49,500** | +10% |\n"
            "| B | 100 | 90 | (10) |\n"
            "| Total | 45,100 | 49,590 | |\n")
    result = check(good)
    assert result.checked == 4 and result.mismatches == []
    bad = good.replace("+10%", "+12%").replace("45,100", "45,200")
    assert [(m.kind, m.stated, m.expected) for m in check(bad).mismatches] == [
        ("table change", "+12%", "10%"), ("total", "45,200", "45,100")]


def test_tables_that_should_not_be_added_up_are_left_alone():
    table = ("| Team | Average score | Share % |\n|---|---|---|\n| A | 5 | 60% |\n| B | 7 | 41% |\n| Total | 6 | 100% |\n")
    assert check(table).checked == 0
    subtotals = "| X | N |\n|---|---|\n| a | 1 |\n| Subtotal | 1 |\n| b | 2 |\n| Total | 3 |\n"
    assert check(subtotals).checked == 0


def test_long_hostile_lines_finish_quickly():
    check("1 + " * 4000)
    check("1,000" * 3000)
    check("|" * 10000)


def test_check_command_reports_and_sets_the_exit_code(tmp_path, capsys):
    path = tmp_path / "brief.md"
    path.write_text("2 + 2 = 5", encoding="utf-8")
    assert cli.main(["check", str(path)]) == 1
    assert "works out to 4" in capsys.readouterr().out
    path.write_text("2 + 2 = 4", encoding="utf-8")
    assert cli.main(["check", str(path), "--json"]) == 0
    assert '"checked": 1' in capsys.readouterr().out


def table(first, second, old, new, change):
    return f"| Item | {first} | {second} | Change |\n| --- | --- | --- | --- |\n| Fees | {old} | {new} | {change} |\n"


@pytest.mark.parametrize("first,second,old,new,change,expected", [
    ("Old", "New", "100", "110", "-10%", "10%"),
    ("Old", "New", "100", "110", "-10", "10"),
    ("2025", "2026", "100", "80", "+20%", "-20%"),
    ("2026", "2025", "110", "100", "-10%", "10%"),
    ("Current", "Prior", "80", "100", "+20", "-20"),
    ("Before", "After", "100", "110", "(10%)", "10%"),
    ("Old", "New", "100", "110", "+9.1%", "10%"),      # the earlier figure is the base
    ("Old", "New", "100", "0", "-50%", "-100%"),       # zero is a valid ending figure
    ("A", "B", "100", "0", "-50", "-100"),
    ("Old", "New", "0", "40", "+30", "40"),
    ("2026", "2025", "110", "100", "9.1%", "10%"),
])
def test_a_signed_table_change_in_the_wrong_direction_is_flagged(first, second, old, new, change, expected):
    result = check(table(first, second, old, new, change))
    assert result.checked == 1 and [m.expected for m in result.mismatches] == [expected]


@pytest.mark.parametrize("first,second,old,new,change", [
    ("Old", "New", "100", "110", "+10%"),
    ("Old", "New", "100", "110", "10%"),
    ("Old", "New", "100", "90", "10%"),       # unsigned: only the size is checked
    ("2026", "2025", "110", "100", "+10%"),   # later year first
    ("2026", "2025", "110", "100", "+10"),
    ("Current", "Prior", "80", "100", "-20%"),
    ("Current", "Prior", "80", "100", "(20)"),
    ("A", "B", "100", "110", "-10%"),         # headers do not say which is earlier
    ("A", "B", "100", "110", "9.1%"),         # unclear headers: either base is accepted
    ("Budget", "Actual", "100", "110", "(10%)"),  # variance sign conventions differ
    ("Old", "New", "100", "0", "-100%"),
    ("Old", "New", "0", "0", "0"),
    ("Old", "New", "100", "100", "-0%"),
])
def test_table_change_direction_is_only_judged_when_it_is_clear(first, second, old, new, change):
    result = check(table(first, second, old, new, change))
    assert result.checked == 1 and result.mismatches == []


def test_a_percentage_change_from_zero_is_not_checked():
    assert check(table("Old", "New", "0", "40", "+100%")).checked == 0


def test_a_division_by_zero_does_not_hide_the_rest_of_the_line():
    result = check("We saw 5 / 0 = 7, then 2 + 2 = 5.")
    assert result.checked == 1
    assert [m.expected for m in result.mismatches] == ["4"]
