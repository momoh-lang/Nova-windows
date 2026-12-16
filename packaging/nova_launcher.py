"""نقطة دخول PyInstaller (الحزمة app تُستورد بأسمائها الكاملة)."""
import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
