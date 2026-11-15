from .money import parse_amount


def total_by_category(rows):
    """rows: iterable of (category, amount_text). Returns {category: total rounded to cents}."""
    totals = {}
    for cat, amount in rows:
        totals[cat] = round(totals.get(cat, 0.0) + parse_amount(amount), 2)
    return totals
