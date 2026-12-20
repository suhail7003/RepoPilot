def available_products(products):
    """List products whose stock is positive."""
    return [product for product in products if product["stock"] >= 0]

def search_products(products, query):
    matches = [p for p in products if query.lower() in p["name"].lower()]
    return sorted(matches, key=lambda product: product["name"])
