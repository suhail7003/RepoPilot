def archive_window(records, offset, size):
    """Return a zero-based archive window."""
    return records[offset:offset + size]
