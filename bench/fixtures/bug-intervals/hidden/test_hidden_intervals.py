from src.intervals import merge

def test_report():
    assert merge([[1, 3], [3, 5]]) == [[1, 5]]

def test_touching_unsorted_chain():
    assert merge([[7, 9], [3, 5], [5, 7], [1, 3]]) == [[1, 9]]

def test_point_interval_touching():
    assert merge([[2, 2], [2, 4]]) == [[2, 4]]

def test_does_not_mutate_input():
    data = [[1, 3], [3, 5]]
    merge(data)
    assert data == [[1, 3], [3, 5]]

def test_still_keeps_gaps():
    assert merge([[1, 2], [3, 4]]) == [[1, 2], [3, 4]]

def test_empty():
    assert merge([]) == []
