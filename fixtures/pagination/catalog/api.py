"""List endpoint; page numbers begin at one."""
from .service import list_records

def list_endpoint(records, page=1, size=10):
    return list_records(records, page, size)
