"""طبقة الأمان: تصنّف كل خطوة قبل تنفيذها.

SAFE    : تُنفَّذ مباشرة (لو الصلاحية مفعّلة).
CONFIRM : تحتاج تأكيدًا صريحًا من المستخدم في كل مرة (لا يوجد "تذكّر اختياري").
BLOCKED : ترفضها NOVA دائمًا، حتى لو أكد المستخدم.

هذه الطبقة تعمل على أي خطة، سواء جاءت من المحلّل المحلي أو من نموذج ذكاء اصطناعي.
"""
from __future__ import annotations

import ntpath
import os
import re
import shlex
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict

from app.computer.catalog import resolve_folder


class Risk(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


@dataclass
class Decision:
    risk: Risk
    reason: str = ""


# عمليات لا تُنفَّذ أبدًا من NOVA
_BLOCKED_COMMAND = re.compile(
    r"(\bformat\b\s+[a-z]:|\bdiskpart\b|\bbcdedit\b|\bcipher\s+/w|\bvssadmin\b.*delete|"
    r"\bdel\b.*\s/[sfq]|\brd\b.*\s/s|\brmdir\b.*\s/s|\brm\s+-rf?\b|\breg\s+delete\b|"
    r"\bnet\s+user\b|\bschtasks\b.*\bcreate\b|\bpowershell\b.*-enc|\bInvoke-Expression\b|\biex\b|"
    r"\bpython[0-9.]*(?:w)?(?:\.exe)?\s+(?:-c|-m)\b|\bpy(?:\.exe)?\s+-c\b|\bcmd(?:\.exe)?\s+/[ck]\b|"
    r"\bmshta\b|\bwscript\b|\bcscript\b|\brundll32\b|\bregsvr32\b|\bcertutil\b.*-urlcache|\bbitsadmin\b|"
    r"\bwmic\b.*\bdelete\b|\bsc\s+(?:delete|stop)\b|\btaskkill\b.*\s/f\b|\bformat-volume\b|\bremove-item\b.*-recurse|"
    r"\bshutdown\b|\bcurl\b.*\|\s*(sh|bash|powershell)|\bTakeown\b|\bicacls\b)",
    re.IGNORECASE,
)
_COMMAND_CONTROL = re.compile(r"[&|;<>`\n\r]|\$\(|\b(?:cmd|powershell|pwsh|bash|sh)\b", re.IGNORECASE)
_ALLOWLISTED_COMMANDS = frozenset({"echo"})

# عمليات حرجة في النظام لا نغلقها
PROTECTED_PROCESSES = {
    "system", "smss", "csrss", "wininit", "winlogon", "services", "lsass", "svchost",
    "dwm", "explorer", "taskmgr", "msmpeng", "securityhealthservice", "python", "pythonw",
}

# اختصارات خطيرة أو تغيّر النظام
_RISKY_HOTKEYS = {
    ("alt", "f4"), ("win", "r"), ("ctrl", "alt", "delete"), ("ctrl", "shift", "delete"),
    ("shift", "delete"), ("win", "l"), ("ctrl", "shift", "esc"),
}

_SYSTEM_PATH_PREFIXES = (
    "c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata", "c:\\users\\default",
    "c:\\$recycle.bin", "c:\\system volume information", "c:\\boot", "c:\\recovery",
    "\\etc", "\\usr", "\\bin", "\\sbin", "\\boot", "\\system", "\\var", "\\lib", "\\proc", "\\dev",
)


def normalize_path(path: str) -> str:
    """مسار موحّد للمقارنة: توسيع ~ ، تحويل / إلى \\ ، حل .. و . ، حروف صغيرة، بدون \\ أخيرة."""
    p = os.path.expanduser(str(path).strip().strip("\"'"))
    p = ntpath.normpath(p.replace("/", "\\")).lower()
    return p.rstrip("\\") if len(p) > 3 else p


def _is_absolute(path: str) -> bool:
    p = os.path.expanduser(str(path).strip().strip("\"'")).replace("/", "\\")
    return bool(re.match(r"^(?:[A-Za-z]:\\|\\)", p))


def is_protected_path(path: str) -> bool:
    """مسارات لا تُحذف أبدًا: جذر القرص، مجلدات النظام (بحدود مجلد صحيحة)، مجلد المستخدم نفسه أو C:\\Users."""
    p = normalize_path(path)
    if not p or p in (".", "\\") or re.fullmatch(r"[a-z]:\\?", p):
        return True
    for prefix in _SYSTEM_PATH_PREFIXES:
        if p == prefix or p.startswith(prefix + "\\"):
            return True
    home = normalize_path("~")
    return p in (home, "c:\\users") or (home != "~" and home.startswith(p + "\\"))


# نص مكتوب يشبه أمر Shell/Python: الكتابة في نافذة طرفية قد تنفّذه (ثغرة غير مباشرة للتحايل)
_SHELL_LIKE = re.compile(
    r"(^\s*(?:powershell|pwsh|cmd|python[0-9.]*|py|curl|wget|rm|del|rmdir|rd|net|reg|sc|taskkill|shutdown|"
    r"sudo|chmod|chown|mkfs|dd|format|schtasks|wmic|certutil|bitsadmin|invoke-\w+|start-process|remove-item)\b"
    r"|&&|\|\||[|;]\s*(?:powershell|cmd|bash|sh)\b|`|\$\(|\bimport\s+os\b|\bsubprocess\b|\bos\.system\b)",
    re.IGNORECASE,
)
TERMINAL_TITLE = re.compile(
    r"(command prompt|cmd\.exe|powershell|pwsh|windows terminal|terminal|\bbash\b|\bwsl\b|"
    r"\bpython\b|conhost|ubuntu|git bash|\bmsys\b|مطالبة الأوامر)", re.IGNORECASE)


def looks_like_shell_command(text: str) -> bool:
    return bool(_SHELL_LIKE.search(text or ""))


def validate_allowlisted_command(command: str) -> bool:
    """تسمح بأمر تشخيصي بسيط فقط، بلا Shell grammar أو مفسرات أو chaining."""
    raw = str(command or "").strip()
    if not raw or _COMMAND_CONTROL.search(raw) or _BLOCKED_COMMAND.search(raw):
        return False
    try:
        parts = shlex.split(raw, posix=False)
    except ValueError:
        return False
    if not parts:
        return False
    executable = ntpath.basename(parts[0].strip("\"'" )).lower()
    return executable in _ALLOWLISTED_COMMANDS


def _norm_keys(keys) -> tuple:
    return tuple(sorted(str(k).lower() for k in keys))


def classify(tool: str, args: Dict[str, Any]) -> Decision:
    """يقرّر مستوى خطورة الخطوة."""
    if tool == "run_command":
        cmd = str(args.get("command", ""))
        if not validate_allowlisted_command(cmd):
            return Decision(Risk.BLOCKED, "أمر النظام غير موجود في القائمة المسموحة أو يحتوي Shell grammar")
        return Decision(Risk.CONFIRM, "تنفيذ أمر نظام")

    if tool == "delete_path":
        raw = str(args.get("path", ""))
        if resolve_folder(raw) is not None:
            return Decision(Risk.BLOCKED, "لا أحذف مجلدات المستخدم الرئيسية كاملة (Downloads/Documents/Desktop...)")
        if not _is_absolute(raw):
            return Decision(Risk.BLOCKED, "الحذف يتطلب مسارًا كاملًا (مثل C:\\Users\\...\\file.txt)، لا مسارًا نسبيًا")
        if is_protected_path(raw):
            return Decision(Risk.BLOCKED, "لا يمكن حذف ملفات النظام أو جذر القرص أو مجلد المستخدم نفسه")
        return Decision(Risk.CONFIRM, "حذف ملف أو مجلد")

    if tool in ("install_software", "uninstall_software", "change_system_setting"):
        return Decision(Risk.CONFIRM, "تغيير مهم في النظام")

    if tool == "close_app":
        name = str(args.get("name", "")).lower().replace(".exe", "")
        if name in PROTECTED_PROCESSES:
            return Decision(Risk.BLOCKED, "برنامج حرج في النظام لا يُغلق")
        return Decision(Risk.CONFIRM, "إغلاق برنامج (قد تضيع بيانات غير محفوظة)")

    if tool == "type_text":
        text = str(args.get("text", ""))
        if _BLOCKED_COMMAND.search(text):
            return Decision(Risk.BLOCKED, "النص المطلوب كتابته يشبه أمرًا خطيرًا")
        if looks_like_shell_command(text):
            return Decision(Risk.BLOCKED, "رفضت كتابة نص يشبه أمر Shell/Python لتجنب تنفيذ غير مقصود")
        return Decision(Risk.SAFE)

    if tool == "press_keys":
        keys = args.get("keys") or []
        if isinstance(keys, str):
            keys = [k for k in re.split(r"[+\s]+", keys) if k]
        if _norm_keys(keys) in {_norm_keys(h) for h in _RISKY_HOTKEYS}:
            return Decision(Risk.CONFIRM, "اختصار قد يغلق أو يغيّر النظام")
        return Decision(Risk.SAFE)

    return Decision(Risk.SAFE)
