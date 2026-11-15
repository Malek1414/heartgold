from src.cache import LRUCache

def test_report():
    c = LRUCache(2)
    c.put("a", 1); c.put("b", 2); c.get("a"); c.put("c", 3)
    assert c.get("a") == 1 and c.get("b") is None and c.get("c") == 3

def test_put_existing_refreshes_and_updates():
    c = LRUCache(2)
    c.put("a", 1); c.put("b", 2); c.put("a", 10); c.put("c", 3)
    assert c.get("a") == 10 and c.get("b") is None and len(c) == 2

def test_get_missing_does_not_insert():
    c = LRUCache(1)
    assert c.get("x", 5) == 5 and len(c) == 0

def test_plain_eviction_still_works():
    c = LRUCache(2)
    c.put(1, 1); c.put(2, 2); c.put(3, 3)
    assert c.get(1) is None and len(c) == 2
