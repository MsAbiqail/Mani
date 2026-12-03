from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def q(value: Decimal | str | int | float) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_balance(income: Decimal | str | int | float, expenses: Decimal | str | int | float) -> Decimal:
    return q(income) - q(expenses)


def calculate_savings_rate(income: Decimal | str | int | float, savings: Decimal | str | int | float) -> Decimal:
    income_value = q(income)
    savings_value = q(savings)
    if income_value == 0:
        return Decimal("0.00")
    rate = (savings_value / income_value) * Decimal("100")
    return rate.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_percentage_change(current: Decimal | str | int | float, previous: Decimal | str | int | float) -> Decimal | None:
    current_value = q(current)
    previous_value = q(previous)
    if previous_value == 0:
        return None
    change = ((current_value - previous_value) / abs(previous_value)) * Decimal("100")
    return change.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def summarize_budget(limit_amount: Decimal | str | int | float, spent_amount: Decimal | str | int | float, warning_threshold: float | int | Decimal = 80) -> dict:
    limit_value = q(limit_amount)
    spent_value = q(spent_amount)
    remaining = limit_value - spent_value
    percent_used = Decimal("0.00")
    if limit_value > 0:
        percent_used = (spent_value / limit_value) * Decimal("100")
    percent_used = percent_used.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "limit": limit_value,
        "spent": spent_value,
        "remaining": remaining,
        "percent_used": percent_used,
        "is_warning": percent_used >= q(warning_threshold),
    }
