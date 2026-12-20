from stockroom.api import list_available
from stockroom.shipping import box_count

def test_in_stock_is_available():
    assert len(list_available([{"name":"Pen", "stock":1}])) == 1

def test_full_boxes():
    assert box_count(8) == 2
