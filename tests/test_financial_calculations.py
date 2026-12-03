from decimal import Decimal

from mani_app.financial import calculate_balance, calculate_percentage_change, calculate_savings_rate, summarize_budget


def test_calculate_balance():
    income = Decimal("50000")
    expenses = Decimal("32000")
    assert calculate_balance(income, expenses) == Decimal("18000")


def test_calculate_savings_rate():
    income = Decimal("50000")
    savings = Decimal("18000")
    assert calculate_savings_rate(income, savings) == Decimal("36.00")


def test_calculate_percentage_change():
    assert calculate_percentage_change(Decimal("120"), Decimal("100")) == Decimal("20.00")
    assert calculate_percentage_change(Decimal("80"), Decimal("100")) == Decimal("-20.00")
    assert calculate_percentage_change(Decimal("120"), Decimal("0")) is None


def test_summarize_budget():
    summary = summarize_budget(Decimal("15000"), Decimal("12000"))
    assert summary["remaining"] == Decimal("3000")
    assert summary["percent_used"] == Decimal("80.00")
    assert summary["is_warning"] is True
