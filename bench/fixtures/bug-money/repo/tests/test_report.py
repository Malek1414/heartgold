from src.report import total_by_category

def test_simple():
    assert total_by_category([("food", "12.50"), ("food", "2.50"), ("rent", "-3")]) == {"food": 15.0, "rent": -3.0}
