"""تشغيل NOVA مع Windows (اختياري، مطفأ افتراضيًا، سهل الإيقاف).

الآلية الوحيدة: قيمة «NOVA» تحت HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run (المستخدم الحالي فقط،
بلا صلاحيات مدير، وتظهر في Task Manager ← Startup وفي Settings ← Apps ← Startup حيث يمكن إيقافها).
لا مهام مجدولة، لا خدمات، لا ملفات مخفية. على غير Windows: غير متاح.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "NOVA"


def _winreg():
    if sys.platform != "win32":
        return None
    import winreg
    return winreg


def command_for(exe: Optional[str] = None) -> Optional[str]:
    """أمر التشغيل. فقط للنسخة المجمّعة (NOVA.exe). من المصدر لا نسجّل شيئًا (غير موثوق)."""
    if exe is None:
        if not getattr(sys, "frozen", False):
            return None
        exe = sys.executable
    return f'"{Path(exe)}" --background'


def is_supported() -> bool:
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def is_enabled(winreg=None) -> bool:
    wr = winreg or _winreg()
    if wr is None:
        return False
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY, 0, wr.KEY_READ) as k:
            value, _ = wr.QueryValueEx(k, VALUE_NAME)
        return bool(value)
    except OSError:
        return False


def enable(exe: Optional[str] = None, winreg=None) -> bool:
    wr = winreg or _winreg()
    cmd = command_for(exe)
    if wr is None or cmd is None:
        return False
    try:
        with wr.CreateKey(wr.HKEY_CURRENT_USER, RUN_KEY) as k:
            wr.SetValueEx(k, VALUE_NAME, 0, wr.REG_SZ, cmd)
        return True
    except OSError:
        return False


def disable(winreg=None) -> bool:
    """يحذف القيمة. يرجع True أيضًا لو لم تكن موجودة (الهدف تحقق: غير مفعّل)."""
    wr = winreg or _winreg()
    if wr is None:
        return False
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY, 0, wr.KEY_SET_VALUE) as k:
            wr.DeleteValue(k, VALUE_NAME)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
