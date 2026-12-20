def paginate(records, page, size):
    start = page * size
    return records[start:start + size]
