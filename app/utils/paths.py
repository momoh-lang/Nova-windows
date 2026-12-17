import os
import sys
import tempfile
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
PORTABLE_FLAG = "portable.flag"


def _same_dir(a: Path, b: Path) -> bool:
    """FIX (PR #1 CI investigation): مقارنة مسارين على Windows بطريقة موحّدة.
    Windows قد يعطي مسار TEMP بصيغة 8.3 المختصرة (C:\\Users\\RUNNER~1\\...) بينما resolve()
    يعطي الصيغة الطويلة، فنفشل في إيجاد portable.flag ونتيح البيانات إلى LOCALAPPDATA
    بدل بجانب الـEXE. normcase يحل حالة الأحرف والشرطات، وresolve يحل 8.3 على القرص."""
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return False


if FROZEN:
    # EXE مجمّع (PyInstaller): الملفات المضمّنة (assets, config) في _MEIPASS أو بجانب الـEXE.
    EXE_DIR = Path(sys.executable).resolve().parent
    BASE_DIR = Path(getattr(sys, "_MEIPASS", EXE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parents[2]
    EXE_DIR = BASE_DIR


def is_portable(exe_dir: Path = None, frozen: bool = None) -> bool:
    """النسخة المحمولة: ملف portable.flag بجانب NOVA.exe ⇒ البيانات بجانبه (مجلد قابل للنقل)."""
    exe_dir = EXE_DIR if exe_dir is None else exe_dir
    frozen = FROZEN if frozen is None else frozen
    try:
        if not bool(frozen):
            return False
        # FIX: قد يصل exe_dir بصيغة 8.3 (من TEMP) بينما مسار EXE الحقيقي بصيغة طويلة، والعكس.
        # نقارن الشكلين الموحّدين حتى لا نخطئ التعرف على النسخة المحمولة.
        return any(_same_dir(exe_dir, Path(str(p)).parent) for p in Path(exe_dir).glob("portable.flag")) or \
            _same_dir(exe_dir / PORTABLE_FLAG.parent, exe_dir) and (Path(exe_dir) / PORTABLE_FLAG).is_file()
    except OSError:
        return False


def _writable_dir(path: Path) -> bool:
    """هل نستطيع الكتابة فعلًا هنا؟ (مجلد داخل Program Files مثلًا يفشل)."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".nova_write_test"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _pick_home() -> Path:
    """مجلد البيانات والسجلات: NOVA_HOME لو حددته، وإلا مجلد المشروع، وإلا مجلد المستخدم كملاذ أخير."""
    override = os.environ.get("NOVA_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    if FROZEN:
        if is_portable():
            if _writable_dir(EXE_DIR / "data"):
                return EXE_DIR
        else:
            # نسخة مثبّتة: البيانات والسجلات وملف .env في %LOCALAPPDATA%\\NOVA (تبقى بعد التحديث، ولا يمحوها إلغاء التثبيت)
            local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "NOVA"
            if _writable_dir(local / "data"):
                return local
    elif _writable_dir(BASE_DIR / "data"):
        return BASE_DIR
    fallback = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "NOVA"
    if _writable_dir(fallback / "data"):
        return fallback
    return Path(tempfile.gettempdir()) / "NOVA"


def pick_models_dir(home: Path, platform: str = sys.platform, env=None) -> Path:
    """مجلد نماذج Vosk. مكتبة Vosk الأصلية قد تفشل مع مسارات غير لاتينية على Windows
    (مثل اسم مستخدم عربي)، فنختار مسارًا لاتينيًا تلقائيًا عند الحاجة.
    NOVA_MODELS_DIR يتجاوز كل شيء."""
    env = os.environ if env is None else env
    override = (env.get("NOVA_MODELS_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    default = home / "models"
    if platform == "win32" and not str(default).isascii():
        public = env.get("PUBLIC") or r"C:\Users\Public"
        alt = Path(public) / "NOVA" / "models"
        if str(alt).isascii():
            return alt
    return default


HOME_DIR = _pick_home()
ASSETS_DIR = BASE_DIR / "assets"
ENV_DIR = HOME_DIR      # مكان ملف .env (المصدر: بجانب المشروع، مثبّت: LOCALAPPDATA\\NOVA، محمول: بجانب EXE)
DATA_DIR = HOME_DIR / "data"
LOGS_DIR = HOME_DIR / "logs"
MODELS_DIR = pick_models_dir(HOME_DIR)