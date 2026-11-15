from src.money import parse_amount
from src.report import total_by_category

def test_report():
    assert total_by_category([("rent", "1,234.50")]) == {"rent": 1234.5}

def test_millions():
    assert parse_amount("12,345,678.90") == 12345678.9

def test_negative_with_separator():
    assert parse_amount("-1,000") == -1000.0

def test_whitespace():
    assert parse_amount("  2,000.25 ") == 2000.25

def test_plain_still_works():
    assert parse_amount("7.5") == 7.5 and parse_amount("-3") == -3.0

def test_mixed_totals():
    assert total_by_category([("a", "1,000"), ("a", "0.5"), ("b", "2,500.75")]) == {"a": 1000.5, "b": 2500.75}
