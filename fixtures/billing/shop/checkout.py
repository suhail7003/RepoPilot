from .pricing import subtotal, discount_amount

def receipt(items, rate_percent=0):
    amount = subtotal(items)
    discount = discount_amount(amount, rate_percent)
    return {"subtotal": amount, "discount": discount, "total": amount - discount}
