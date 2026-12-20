# Reference answer, outside the indexed sample

The endpoint is one-based, but the pagination helper uses page * size. Use
(page - 1) * size and assert the actual first and second page contents. The
archive helper has an unrelated zero-based contract and should not change.
