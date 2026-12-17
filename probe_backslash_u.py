# Backslash-u probe
import re
_P = re.compile(r"[\u064B-\u0652\u0640]")
_Q = re.sub(r"[^0-9a-z\u0600-\u06FF]+", "", "test")
print(bool(_P), _Q)
