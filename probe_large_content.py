# Large content probe
LINE = "x" * 100 + "\n"
content = "".join(LINE for _ in range(110))  # ~11 KB
print(content[:50])
