import re
from typing import Optional

from app.core.enums import ConstraintSource
from app.parsers.mishmarot_constraints_parser import is_mishmarot_constraints_page

# What each export carries that the other doesn't (see the parsers):
# Mishmarot's schedule page puts its employees in an inline script (ovedData[1]={ovedId:'105737', ...}),
# and its constraints page has a table row per employee (is_mishmarot_constraints_page);
# Yalam draws them in a table with the wac-table class.
_MISHMAROT_SIGNATURE = re.compile(r"ovedData\[\d+\]\s*=\s*\{\s*ovedId\s*:")
# wac-table as a whole class name (not e.g. wac-table-old)
_YALAM_SIGNATURE = re.compile(
    r"<table\b[^>]*\bclass\s*=\s*[\"'][^\"']*(?<![\w-])wac-table(?![\w-])", re.IGNORECASE
)


def detect_source(html_content: str) -> Optional[ConstraintSource]:
    """
    Tells which external system a constraints export came from, by the markup its parser reads.
    Returns None when the page matches neither system, or both.
    """
    is_mishmarot = bool(_MISHMAROT_SIGNATURE.search(html_content)) or is_mishmarot_constraints_page(html_content)
    is_yalam = bool(_YALAM_SIGNATURE.search(html_content))

    if is_mishmarot == is_yalam:
        return None
    return ConstraintSource.MISHMAROT if is_mishmarot else ConstraintSource.YALAM
