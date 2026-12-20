"""Pricing helpers for the receipt service."""
from decimal import Decimal

def subtotal(items):
    return sum(item["price_cents"] * item["quantity"] for item in items)

def discount_amount(subtotal_cents, rate_percent):
    """Return the percentage discount rounded to the nearest cent."""
    return int(Decimal(subtotal_cents) * Decimal(rate_percent) / 100)
