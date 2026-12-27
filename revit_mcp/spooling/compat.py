# -*- coding: UTF-8 -*-
"""Python 2 (IronPython 2.7) / Python 3 compatibility shims."""
import sys

PY2 = sys.version_info[0] == 2

if PY2:  # pragma: no cover - exercised only inside Revit
    string_types = (str, unicode)  # noqa: F821
    text_type = unicode  # noqa: F821

    def iteritems(d):
        return d.iteritems()
else:
    string_types = (str,)
    text_type = str

    def iteritems(d):
        return iter(d.items())
