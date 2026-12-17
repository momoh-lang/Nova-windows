"""مشغّل الاختبارات (يكتشف الاختبارات تلقائيًا) ويولّد TEST_REPORT.md من النتائج الفعلية.

    python run_tests.py              اختبارات الوحدة (تعمل على أي نظام، بدون أجهزة)
    python run_tests.py --report     + يكتب TEST_REPORT.md بما نُفِّذ فعلًا
    python run_tests.py --windows    اختبارات Windows الحقيقية (انظر tests/windows_integration/test_windows_real.py)

اختبارات الوحدة لا تتحكم بالجهاز أبدًا: NOVA_TEST_MODE=1 يجعل SystemBackend يرفض أي إجراء حقيقي.
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import subprocess
import sys
import time
import unittest
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ["NOVA_TEST_MODE"] = "1"

LEGACY = [("test_audio_flow.py", "Phase 3.5 audio flow (headless)"),
          ("test_assistant_core.py", "Phase 4 core (legacy script)"),
          ("test_modules.py", "Phase 4 TTS/screen/game (legacy script)")]


def _ci_emit(level: str, message: str) -> None:
    """بث رسالة كأمر سير عمل GitHub Actions (::error ::) لتظهر في تعليقات check-run.

    FIX (PR #1 CI investigation): حصة رفع Artifacts منتهية، فلا يمكن تنزيل سجل المهمة
    ولا TEST_REPORT.md المرفوع. أوامر السير عمل تظهر مباشرة في تعليقات check-run
    التي تُقرأ بدون صلاحيات admin، فتتيح تشخيص الفشلات من واجهة PR."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    safe = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level} ::{safe}", flush=True)


class Collect(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.rows = OrderedDict()            # module -> dict(counts)
        self.skip_reasons = []
        self.failures_detail = []

    def _bucket(self, test):
        mod = test.id().rsplit(".", 2)[0] if test.id().count(".") >= 2 else test.id()
        return self.rows.setdefault(mod, dict(ran=0, ok=0, fail=0, error=0, skip=0, xfail=0))

    def startTest(self, test):
        super().startTest(test)
        self._bucket(test)["ran"] += 1

    def addSuccess(self, test):
        super().addSuccess(test)
        self._bucket(test)["ok"] += 1

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._bucket(test)["fail"] += 1
        self.failures_detail.append(f"FAIL {test.id()}")
        _ci_emit("error", f"FAIL {test.id()}: {err[1] if len(err) > 1 else ''}"[:240])

    def addError(self, test, err):
        super().addError(test, err)
        self._bucket(test)["error"] += 1
        self.failures_detail.append(f"ERROR {test.id()}")
        _ci_emit("error", f"ERROR {test.id()}: {err[1] if len(err) > 1 else ''}"[:240])

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._bucket(test)["xfail"] += 1

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._bucket(test)["skip"] += 1
        self.skip_reasons.append((test.id(), reason))


def run_suite(start_dir: str):
    suite = unittest.TestLoader().discover(start_dir, top_level_dir=str(ROOT))
    runner = unittest.TextTestRunner(verbosity=1, resultclass=Collect, stream=sys.stdout)
    t0 = time.time()
    result = runner.run(suite)
    return result, time.time() - t0


def run_legacy():
    rows = []
    for script, label in LEGACY:
        t0 = time.time()
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, script], capture_output=True, text=True, encoding="utf-8", env=env)
        m = re.search(r"(\d+)/(\d+) checks passed", r.stdout)
        counts = f"{m.group(1)}/{m.group(2)}" if m else "?"
        ok = r.returncode == 0
        # FIX (PR #1 CI investigation): السكربتات الأصلية لا تبث تعليقات CI بنفسها؛
        # عند فشلها نلتقط آخر أسطرها حتى يظهر أي فحص فشل في تعليقات check-run
        # دون الحاجة لسجل المهمة (المحجوب بصلاحيات admin).
        if not ok:
            tail = (r.stdout or "").strip().splitlines()[-6:]
            tail_s = " | ".join(t.strip()[:80] for t in tail if t.strip())
            _ci_emit("error", f"LEGACY FAIL {script} ({counts}): {tail_s}"[:240])
        rows.append((script, label, counts, ok, round(time.time() - t0, 1)))
    return rows


UNVERIFIED = """\
## غير مُتحقَّق منه (يحتاج Windows حقيقيًا — لم يُشغَّل في بيئة التطوير)

بيئة التطوير كانت Linux بدون PySide6 وبدون شاشة أو ميكروفون أو لوحة مفاتيح. لذلك **لم يُختبر فعليًا**:

| المجال | ما لم يُتحقَّق منه |
|---|---|
| الواجهة | ظهور الدب، الشفافية، السحب والإفلات، حفظ الموضع، الحركات المرئية، لون/شكل زر STOP، قائمة Tray، حوار التأكيد |
| الرسم | شكل الدب الفعلي وحركاته (اختُبر فقط أن الكود لا يرمي استثناءً في كل حالة على رسّام وهمي) |
| الميكروفون | فتح الجهاز، الاستماع، كلمة التنبيه (Vosk)، التعرف على الكلام، أجهزة صوت متعددة |
| النطق | أصوات Windows (System.Speech) ومقاطعتها بقتل العملية |
| التحكم | pyautogui (كيبورد/ماوس)، pygetwindow، لقطة الشاشة، فتح وإغلاق البرامج الفعلي، سلة المحذوفات |
| Esc العام | قراءة GetAsyncKeyState فعليًا (اختُبر المنطق بمفتاح وهمي فقط) |
| قفل النسخة | msvcrt.locking على Windows (اختُبر fcntl على Linux فقط) |
| الشاشة | UI Automation (pywinauto) وOCR (Tesseract) |
| المسارات | تشغيل فعلي من مسار عربي/فيه مسافات على Windows (اختُبر على Linux بنسخة المشروع في مجلد كهذا) |
| السكربتات | تشغيل setup_windows.bat و run_nova.bat و check_setup.bat فعليًا في cmd.exe (فُحصت بالبايتات وبمدقّق صياغة ثابت فقط: CRLF، ASCII، الأقواس داخل الكتل، العناوين، علامات الاقتباس)، وكذلك اختيار py -3.12/3.11/3.10 |
| العمليات | `tasklist`/`taskkill` على Windows بلغات غير الإنجليزية (اختُبر فك الترميز والتحليل بمدخلات وهمية فقط) |
| الحافظة | أن clip.exe يفسّر BOM UTF-16 كما هو موثّق (اختُبر ما يُرسَل فقط) |
| كلمة التنبيه | الأداء على صوت حقيقي ونماذج Vosk الفعلية (اختُبر المنطق بمُعرِّف وهمي مبرمج) |
| بايثون | جُرِّب على 3.12.3 فقط. **3.13 و3.14 لم تُجرَّب إطلاقًا** (لا يوجد مفسّر ولا إنترنت لتنزيل المكتبات هنا): السكربت يقبلهما بتحذير ويثبت التوافق باستيراد فعلي (`check_setup.py --deps`) على جهازك |
| التبعيات على 3.14 | لم تُثبَّت أي تبعية هنا (PySide6/vosk/sounddevice/SpeechRecognition/pyautogui/pillow/pywinauto/pywin32): الحدود الدنيا في `requirements.txt` لـ3.14 مبنية على معرفتنا بإصدارات العجلات ولم تُتحقَّق |
| البوابة والدب الأرجواني | شكل الدب والبوابة وحركتهما والشفافية والسحب (اختُبر المنطق بالكامل والرسم على رسّام وهمي فقط). للمشاهدة: `tests\\windows_integration\\demo_companion.py` |
| الدب يخفي النافذة ويظهرها | إخفاء/إظهار النافذة الفعلي مع كلمة التنبيه وأيقونة Tray (اختُبر التوصيل بـQt وهمي) |
| التشغيل مع Windows | الكتابة الفعلية في HKCU Run (اختُبرت بسجل وهمي) |
| الحزم | **لم يُبنَ NOVA.exe ولا NOVA-Setup.exe ولا ZIP المحمول من PyInstaller/Inno Setup**: لا Windows ولا PyInstaller ولا Inno Setup هنا. اختُبرت أدوات الإصدار (ZIP، SHA-256، التحقق) على مجلد dist وهمي، والـspec و`.iss` بفحص ثابت فقط |
| الفحص الذاتي للنسخة المجمّعة | `NOVA.exe --selftest` لم يُشغَّل (يحتاج النسخة المبنية) |
| المثبّت | التثبيت الصامت والإزالة النظيفة وبدون صلاحيات مدير (اختبار جاهز: `InstallerRoundtrip`) |

للتحقق على جهازك: `python check_setup.py` ثم `set NOVA_WINDOWS_INTEGRATION=1` ثم `python run_tests.py --windows`.
"""


def write_report(res, unit_secs, legacy, win_note=""):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# TEST_REPORT", "",
        f"- التاريخ: {now}",
        f"- النظام: {platform.platform()}  ·  Python {platform.python_version()}",
        f"- هذا التقرير **مولَّد تلقائيًا** من نتائج التشغيل الفعلي بواسطة `python run_tests.py --report`.", "",
        "## الأوامر التي نُفِّذت", "",
        "```", "python run_tests.py --report", "  └─ unittest discover tests/unit  (NOVA_TEST_MODE=1)",
        "  └─ python test_audio_flow.py / test_assistant_core.py / test_modules.py  (السكربتات الأصلية)", "```", "",
        "## نتائج اختبارات الوحدة (tests/unit)", "",
        "| الملف | شغّلت | نجحت | فشلت | أخطاء | تخطّت | فشل متوقع (قيد موثّق) |", "|---|---|---|---|---|---|---|",
    ]
    for mod, c in res.rows.items():
        lines.append(f"| {mod.replace('tests.unit.', '')} | {c['ran']} | {c['ok']} | {c['fail']} | {c['error']} | {c['skip']} | {c['xfail']} |")
    lines += ["", f"**المجموع: {res.testsRun} اختبارًا، فشل {len(res.failures)}، أخطاء {len(res.errors)}، "
                  f"تخطّي {len(res.skipped)}، فشل متوقع موثّق {len(res.expectedFailures)}** (المدة {unit_secs:.1f} ثانية).",
              "«الفشل المتوقع» = قيود معروفة قِيست وتُركت عمدًا (انظر `tests/unit/test_wake_matching.py`)؛ لو أُصلح أحدها سيظهر كـ«نجاح غير متوقع» لتنبّهك.", ""]
    if res.skip_reasons:
        lines += ["### الاختبارات المتخطّاة", ""]
        lines += [f"- `{i}` — {r}" for i, r in res.skip_reasons] + [""]
    if res.failures_detail:
        lines += ["### الإخفاقات", ""] + [f"- {d}" for d in res.failures_detail] + [""]
    lines += ["## السكربتات الأصلية (محفوظة كما هي)", "", "| السكربت | الوصف | الفحوصات | النتيجة | الزمن (ث) |", "|---|---|---|---|---|"]
    for script, label, counts, ok, secs in legacy:
        lines.append(f"| {script} | {label} | {counts} | {'✅ نجح' if ok else '❌ فشل'} | {secs} |")
    lines += ["", "ملاحظة: منطق الواجهة اختُبر عبر **PySide6 وهمي** (`tests/helpers/qtstub`) في عملية منفصلة. هذا يكشف أخطاء "
                  "التوصيل في بايثون فقط، وليس اختبار واجهة حقيقيًا.", "", UNVERIFIED]
    Path("TEST_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print("\nTEST_REPORT.md written")
    # FIX (PR #1 CI investigation): اطبع التقرير في سجل المهمة أيضًا — حصة رفع Artifacts
    # منتهية فالرفع قد يفشل؛ السجل هو القناة المتبقية المتاحة لكل من يفتح تشغيل CI.
    try:
        print("\n===== TEST_REPORT.md =====")
        print(Path("TEST_REPORT.md").read_text(encoding="utf-8"))
        print("===== END TEST_REPORT.md =====")
    except OSError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", action="store_true", help="run real Windows integration tests")
    ap.add_argument("--report", action="store_true", help="write TEST_REPORT.md")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.windows:
        if sys.platform != "win32":
            print("Windows integration tests only run on Windows (all will be skipped here).")
        res, _ = run_suite("tests/windows_integration")
        return 0 if res.wasSuccessful() else 1

    res, secs = run_suite("tests/unit")
    legacy = run_legacy()
    print("\nLegacy scripts:")
    for script, label, counts, ok, s in legacy:
        print(f"  {script:26s} {counts:>8s}  {'PASS' if ok else 'FAIL'}")
    if args.report:
        write_report(res, secs, legacy)
    print(f"\nSUMMARY: ran={res.testsRun} failures={len(res.failures)} errors={len(res.errors)} "
          f"skipped={len(res.skipped)} expected_failures={len(res.expectedFailures)} "
          f"legacy_ok={all(l[3] for l in legacy)}")
    for d in res.failures_detail:
        print(d)
    return 0 if res.wasSuccessful() and all(l[3] for l in legacy) else 1


if __name__ == "__main__":
    sys.exit(main())