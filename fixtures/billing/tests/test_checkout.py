from shop.checkout import receipt

def test_receipt_total():
    assert receipt([{"price_cents": 500, "quantity": 2}], 10)["total"] == 900
