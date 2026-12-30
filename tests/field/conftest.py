"""Keep pytest from collecting a module that only Python 3.14 and later can import."""

import sys

# `--doctest-modules` imports every file it collects.
collect_ignore = (
    ["outside_model_with_lazy_annotations.py"] if sys.version_info < (3, 14) else []
)
