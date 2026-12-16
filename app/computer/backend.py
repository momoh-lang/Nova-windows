"""واجهة التحكم بالجهاز. التنفيذ الحقيقي (Windows) هنا، وللاختبار نستبدله بنسخة وهمية.

* كل الاستيرادات الثقيلة (pyautogui, pygetwindow...) كسولة: غيابها يعطي رسالة واضحة بدل انهيار البرنامج.
* حارس الاختبار: لو NOVA_TEST_MODE=1 فكل دالة تؤثر على الجهاز (تشغيل/إغلاق/كيبورد/ماوس/حذف/أوامر...)
  ترفض العمل وترفع BackendError. فلا يمكن لأي اختبار أن يتحكم بالكمبيوتر الحقيقي بالخطأ.
* ركن الفشل الآمن في pyautogui (الماوس لزاوية الشاشة العلوية اليسرى) يُعامل كـSTOP طارئ.
"""
from __future__ import annotations

import csv
import functools
import io
import locale
import os
import shlex
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from app.utils.logger import get_logger
from app.utils.paths import DATA_DIR

log = get_logger("nova.backend")

IS_WINDOWS = sys.platform == "win32"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


class BackendError(Exception):
    """خطأ واضح يُعرض للمستخدم."""


class FailSafeTriggered(BackendError):
    """المستخدم حرّك الماوس لزاوية الأمان: يُعامل كإيقاف طارئ."""


def decode_output(raw: Optional[bytes]) -> str:
    """يفكّ مخرجات أمر خارجي دون أن يرفع استثناء أبدًا.

    كان الكود يستخدم text=True فيرفع UnicodeDecodeError (وهو ليس OSError ولا SubprocessError فلا يُلتقط)
    لو احتوى المخرج بايتات لا يفهمها ترميز النظام، مثل اسم عملية بحروف خاصة على ويندوز بلغة غير الإنجليزية."""
    if not raw:
        return ""
    enc = locale.getpreferredencoding(False) or "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def parse_tasklist_csv(text: str) -> List[str]:
    """أسماء العمليات (بحروف صغيرة) من مخرج `tasklist /FO CSV /NH`. يتحمل الفواصل وعلامات الاقتباس داخل الأسماء."""
    names: List[str] = []
    for row in csv.reader(io.StringIO(text)):
        if row and row[0].strip():
            names.append(row[0].strip().lower())
    return names


def _need(module: str, pip_name: str):
    try:
        return __import__(module)
    except ImportError as e:
        raise BackendError(f"المكتبة {pip_name} غير مثبتة. شغّل: pip install {pip_name}") from e


def acts_on_system(fn):
    """يرفض التنفيذ أثناء الاختبارات (NOVA_TEST_MODE=1)."""
    @functools.wraps(fn)
    def inner(self, *a, **k):
        if os.environ.get("NOVA_TEST_MODE") == "1":
            raise BackendError(f"محظور في وضع الاختبار: {fn.__name__}")
        return fn(self, *a, **k)
    return inner


def _pag_guard(fn):
    """يحوّل FailSafeException (ركن الشاشة) إلى FailSafeTriggered، وأي خطأ آخر إلى BackendError واضح."""
    @functools.wraps(fn)
    def inner(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except BackendError:
            raise
        except Exception as e:
            if type(e).__name__ == "FailSafeException":
                raise FailSafeTriggered("أوقفتَ NOVA بتحريك الماوس لزاوية الشاشة") from e
            raise BackendError(f"فشل التحكم بالإدخال: {e}") from e
    return inner


class SystemBackend:
    """التنفيذ الحقيقي. Windows هو الهدف؛ بعض الدوال تعمل على غيره لأغراض التطوير."""

    # ---------------- فحص المكتبات الاختيارية (قبل بدء أي خطة)
    @staticmethod
    def module_available(name: str) -> bool:
        import importlib.util
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    # ---------------- البرامج
    @acts_on_system
    def launch(self, command: str) -> None:
        try:
            if IS_WINDOWS:
                if command.endswith(":"):                      # ms-settings: وغيره
                    os.startfile(command)  # type: ignore[attr-defined]
                else:
                    # command يأتي من القائمة البيضاء، لكن لا نعتمد على ذلك كحد أمني:
                    # تشغيله كـ argv يمنع تفسير shell metacharacters لو استُخدمت الدالة
                    # من مسار برمجي آخر.
                    subprocess.Popen([command], shell=False, creationflags=_NO_WINDOW)
            else:
                subprocess.Popen([command])
        except (OSError, FileNotFoundError) as e:
            raise BackendError(f"تعذر تشغيل {command}: {e}") from e

    @acts_on_system
    def terminate(self, process_name: str) -> bool:
        """إغلاق طبيعي (بدون /F) حتى يسأل البرنامج عن حفظ العمل. يرجع True لو وُجدت عملية."""
        if not IS_WINDOWS:
            raise BackendError("إغلاق البرامج مدعوم على Windows فقط")
        exe = process_name if process_name.lower().endswith(".exe") else process_name + ".exe"
        rc, _ = self._run_capture(["taskkill", "/IM", exe], timeout=15)
        return rc == 0

    @acts_on_system
    def launch_target(self, target: str) -> None:
        """يفتح اختصارًا (.lnk/.url) أو رابط steam:// / Epic. المتصل (tools.open_installed) يتحقق من القائمة البيضاء أولًا."""
        if not IS_WINDOWS:
            raise BackendError("فتح البرامج المثبّتة مدعوم على Windows فقط")
        try:
            os.startfile(target)  # type: ignore[attr-defined]
        except OSError as e:
            raise BackendError(f"تعذر تشغيل الهدف: {e}") from e

    # ---------------- الويب والملفات
    @acts_on_system
    def open_url(self, url: str) -> None:
        if not webbrowser.open(url):
            raise BackendError("تعذر فتح المتصفح")

    @acts_on_system
    def open_path(self, path: str) -> None:
        p = Path(path)
        if not p.exists():
            raise BackendError(f"المسار غير موجود: {path}")
        try:
            if IS_WINDOWS:
                os.startfile(str(p))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except OSError as e:
            raise BackendError(f"تعذر فتح {path}: {e}") from e

    @acts_on_system
    def trash_path(self, path: str) -> None:
        """حذف إلى سلة المحذوفات (قابل للاسترجاع). لا حذف نهائي أبدًا."""
        send2trash = _need("send2trash", "send2trash")
        if not Path(path).exists():
            raise BackendError(f"المسار غير موجود: {path}")
        send2trash.send2trash(path)

    def path_exists(self, path: str) -> bool:
        try:
            return Path(path).exists()
        except (OSError, ValueError):
            return False

    # ---------------- الكيبورد والماوس
    def _pag(self):
        pag = _need("pyautogui", "pyautogui")
        pag.FAILSAFE = True          # تحريك الماوس لزاوية الشاشة العلوية اليسرى يوقف كل شيء
        pag.PAUSE = 0.02
        return pag

    @acts_on_system
    @_pag_guard
    def type_text(self, text: str) -> None:
        pag = self._pag()
        if text.isascii():
            pag.write(text, interval=0.01)
        else:                                    # غير ASCII (عربي...): عبر الحافظة
            self._paste(text)

    def _paste(self, text: str) -> None:
        pag = self._pag()
        if not IS_WINDOWS:
            raise BackendError("كتابة النص غير اللاتيني مدعومة على Windows فقط")
        # clip.exe يفسّر المدخل بترميز OEM ما لم يبدأ بعلامة BOM؛ لذلك نضيف BOM صراحة (UTF-16 LE).
        # (مبني على سلوك clip.exe الموثّق؛ لم يُجرَّب على Windows في بيئة التطوير.)
        subprocess.run(["clip"], input=b"\xff\xfe" + text.encode("utf-16le"), check=True,
                       creationflags=_NO_WINDOW)
        pag.hotkey("ctrl", "v")

    @acts_on_system
    @_pag_guard
    def press_keys(self, keys: Sequence[str]) -> None:
        pag = self._pag()
        if len(keys) == 1:
            pag.press(keys[0])
        else:
            pag.hotkey(*keys)

    @acts_on_system
    @_pag_guard
    def mouse_move(self, x: int, y: int) -> None:
        self._pag().moveTo(x, y, duration=0.2)

    @acts_on_system
    @_pag_guard
    def mouse_click(self, x: Optional[int], y: Optional[int], button: str, clicks: int) -> None:
        pag = self._pag()
        if x is not None and y is not None:
            pag.click(x, y, clicks=clicks, button=button)
        else:
            pag.click(clicks=clicks, button=button)

    @acts_on_system
    @_pag_guard
    def mouse_scroll(self, amount: int) -> None:
        self._pag().scroll(amount)

    @acts_on_system
    @_pag_guard
    def key_down(self, key: str) -> None:
        self._pag().keyDown(key)

    @acts_on_system
    @_pag_guard
    def key_up(self, key: str) -> None:
        self._pag().keyUp(key)

    def screen_size(self) -> tuple:
        size = self._pag().size()
        return int(size[0]), int(size[1])

    # ---------------- النوافذ
    def list_windows(self) -> List[str]:
        gw = _need("pygetwindow", "pygetwindow")
        return [t for t in gw.getAllTitles() if t.strip()]

    @acts_on_system
    def focus_window(self, title_part: str) -> str:
        gw = _need("pygetwindow", "pygetwindow")
        part = title_part.lower()
        for w in gw.getAllWindows():
            if w.title.strip() and part in w.title.lower():
                try:
                    if w.isMinimized:
                        w.restore()
                    w.activate()
                except Exception as e:
                    raise BackendError(f"تعذر تفعيل النافذة: {e}") from e
                return w.title
        raise BackendError(f"لا توجد نافذة باسم: {title_part}")

    def active_window_title(self) -> str:
        gw = _need("pygetwindow", "pygetwindow")
        w = gw.getActiveWindow()
        return w.title if w else ""

    # ---------------- لقطة الشاشة (بطلب المستخدم فقط)
    @acts_on_system
    def screenshot(self, path: str) -> str:
        _need("PIL.ImageGrab", "pillow")
        from PIL import ImageGrab
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab().save(path)
        return path

    # ---------------- أوامر النظام (لا تُستدعى من اللغة الطبيعية؛ API برمجي فقط)
    @acts_on_system
    def run_command(self, command: str, timeout: float = 20.0,
                    should_stop: Optional[Callable[[], bool]] = None) -> str:
        """ينفّذ argv مفككًا بلا Shell؛ الحارس الرئيسي يطبق القائمة المسموحة قبل الوصول هنا."""
        try:
            argv = shlex.split(str(command), posix=False)
        except ValueError as e:
            raise BackendError("صيغة الأمر غير صالحة") from e
        if not argv:
            raise BackendError("الأمر فارغ")
        try:
            proc = subprocess.Popen(argv, shell=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    creationflags=_NO_WINDOW)
        except OSError as e:
            raise BackendError(f"تعذر تشغيل الأمر: {e}") from e
        deadline = time.monotonic() + timeout
        while True:
            try:
                # communicate يفرّغ الأنبوب باستمرار (بدونه يتجمد أمر يطبع أكثر من ~64KB فتنتهي المهلة بلا سبب)
                out, _ = proc.communicate(timeout=0.1)
                return decode_output(out).strip()[:500]
            except subprocess.TimeoutExpired:
                if should_stop is not None and should_stop():
                    proc.kill()
                    proc.communicate()
                    raise BackendError("تم إيقاف الأمر")
                if time.monotonic() >= deadline:    # >=: على Windows دقة الساعة ~15ms فمهلة 0 كانت لا تنتهي أبدًا
                    proc.kill()
                    proc.communicate()
                    raise BackendError("انتهت مهلة الأمر")

    @staticmethod
    def _run_capture(args: List[str], timeout: float = 10.0):
        """يشغّل أمرًا بدون Shell ويرجع (returncode, stdout بايتات). لا يفك الترميز (انظر decode_output)."""
        r = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
        return r.returncode, r.stdout

    # ---------------- العمليات (للـGame Assistant)
    def list_processes(self) -> Optional[List[str]]:
        """أسماء العمليات الجارية، أو None لو تعذّر الفحص (لا نخمّن: المتصل يقرر بحذر)."""
        try:
            if IS_WINDOWS:
                rc, raw = self._run_capture(["tasklist", "/FO", "CSV", "/NH"])
                return parse_tasklist_csv(decode_output(raw)) if rc == 0 else None
            rc, raw = self._run_capture(["ps", "-A", "-o", "comm="])
            if rc != 0:
                return None
            return [line.strip().lower() for line in decode_output(raw).splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError, ValueError):
            return None

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def screenshots_dir() -> Path:
    return DATA_DIR / "screenshots"
