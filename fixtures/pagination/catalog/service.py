from .pagination import paginate

def list_records(records, page, size):
    return paginate(records, page, size)
