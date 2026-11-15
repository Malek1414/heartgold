def parse_amount(text):
    """Parse an amount like '12.50' or '-3' into a float."""
    text = text.strip()
    return float(text.split(",")[0])
