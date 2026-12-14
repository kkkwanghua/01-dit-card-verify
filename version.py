# -*- coding: utf-8 -*-
"""Project version metadata.

Single source of truth for release versioning.
"""

VERSION = "1.3.1"


def short_version() -> str:
    parts = VERSION.split(".")
    if len(parts) >= 2:
        return ".".join(parts[:2])
    return VERSION


__version__ = VERSION
