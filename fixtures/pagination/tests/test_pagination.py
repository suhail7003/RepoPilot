from catalog.pagination import paginate

def test_page_length():
    assert len(paginate(list(range(30)), 1, 10)) == 10
