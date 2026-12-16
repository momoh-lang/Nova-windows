import sys
import threading

from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from app.config.settings import Settings
from app.ui.nova_window import NovaWindow
from app.ui.tray import NovaTray
from app.utils.logger import get_logger, redact, setup_logging
from app.utils.paths import LOGS_DIR
from app.utils.single_instance import SingleInstance


def _install_excepthooks(log, get_window) -> None:
    """أي استثناء (في الواجهة أو في thread خلفي) يُسجَّل ويظهر للمستخدم، ولا يضيع بصمت."""
    def report(exc) -> None:
        window = get_window()
        if window is not None:
            try:
                window.report_error(redact(str(exc))[:200])
            except Exception:
                log.exception("failed to show error to the user")

    def handle_exception(exc_type, exc, tb):
        log.error("Unhandled error", exc_info=(exc_type, exc, tb))
        report(exc)

    def handle_thread_exception(args):
        log.error("Unhandled error in thread %s", getattr(args.thread, "name", "?"),
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = handle_exception
    threading.excepthook = handle_thread_exception


def _selftest() -> int:
    """فحص بلا واجهة للنسخة المجمّعة: يستورد كل الوحدات الأساسية ويتحقق من الموارد والمسارات. لا يفتح نافذة ولا ميكروفونًا."""
    import importlib
    from app.utils import paths
    problems = []
    for mod in ("PySide6.QtWidgets", "sounddevice", "speech_recognition", "vosk", "app.core.assistant",
                "app.ui.nova_window", "app.character.companion", "app.memory.store"):
        try:
            importlib.import_module(mod)
        except Exception as e:          # مكتبة أصلية ناقصة أيضًا تُحسب
            problems.append(f"{mod}: {type(e).__name__}: {str(e)[:120]}")
    if not (paths.ASSETS_DIR / "icons" / "nova.ico").is_file():
        problems.append("assets/icons/nova.ico missing")
    if not paths.DATA_DIR.is_dir():
        problems.append("data dir not writable")
    from app import __version__
    print(f"NOVA {__version__} selftest frozen={paths.FROZEN} home={paths.HOME_DIR}")
    for p in problems:
        print("FAIL", p)
    print("SELFTEST OK" if not problems else "SELFTEST FAILED")
    return 0 if not problems else 1


def main() -> int:
    if "--version" in sys.argv[1:]:
        from app import __version__
        print(__version__)
        return 0
    if "--selftest" in sys.argv[1:]:
        return _selftest()
    setup_logging()
    log = get_logger("nova.main")
    log.info("NOVA started")

    holder = {"window": None}
    _install_excepthooks(log, lambda: holder["window"])       # من البداية، قبل إنشاء أي شيء

    app = QApplication(sys.argv)
    app.setApplicationName("NOVA")
    app.setQuitOnLastWindowClosed(False)

    lock = SingleInstance()
    if not lock.acquire():
        log.warning("Another NOVA instance is already running; exiting")
        QMessageBox.information(None, "NOVA", "NOVA تعمل بالفعل (ابحث عن أيقونتها بجانب الساعة).\n"
                                              "NOVA is already running (look for its tray icon).")
        return 0

    try:
        settings = Settings.load()
        window = NovaWindow(settings)
        holder["window"] = window
    except Exception:
        log.exception("NOVA failed to start")
        QMessageBox.critical(None, "NOVA", "تعذر تشغيل NOVA.\nراجع ملف السجل:\n" + str(LOGS_DIR / "nova.log"))
        lock.release()
        return 1

    if getattr(app, "nova_tray", None) is None:                 # أيقونة Tray واحدة فقط
        if QSystemTrayIcon.isSystemTrayAvailable():
            app.nova_tray = NovaTray(app, window)  # نحتفظ بالمرجع طوال تشغيل البرنامج
        else:
            log.warning("System tray غير متاح؛ استخدم كليك يمين على الدب")

    app.aboutToQuit.connect(window.shutdown_voice)

    if "--background" in sys.argv[1:] and getattr(app, "nova_tray", None) is not None:
        window.hide_companion()                 # تشغيل مع Windows: يبدأ في الـTray؛ استدعِه بكلمة التنبيه أو أيقونة Tray
    else:
        window.show()
    window.show_message("أنا NOVA 🧸 اضغط عليّ للكلام. الأوامر مطفأة حتى تفعّلها من كليك يمين ← المساعد", 5000)

    code = app.exec()
    settings.save()
    lock.release()
    log.info("NOVA closed")
    return code


if __name__ == "__main__":
    sys.exit(main())
