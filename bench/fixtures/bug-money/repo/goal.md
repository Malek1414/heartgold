Bug report: total_by_category gives wrong totals when an amount has a thousands separator. For
[("rent", "1,234.50")] it returns {"rent": 1.0} instead of {"rent": 1234.5}.
