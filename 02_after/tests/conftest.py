import sys
import os

# Add 02_after/src to path before any test module is imported.
# Insert at position 0 so it takes priority over 01_before/src
# (both have a 'services' package — they must not collide).
_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
if _src not in sys.path:
    sys.path.insert(0, _src)
