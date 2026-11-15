Bug report: LRUCache evicts entries that were just used. With capacity 2: put a, put b, get a, put c -> a is gone,
but b should have been evicted because a was used more recently.
