import sys
import os

# Add 01_before/src to path before any test module is imported
_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if _src not in sys.path:
    sys.path.insert(0, _src)
