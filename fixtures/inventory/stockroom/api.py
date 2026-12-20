from .catalog import available_products, search_products

def list_available(products):
    return available_products(products)

def find_products(products, query):
    return search_products(products, query)
