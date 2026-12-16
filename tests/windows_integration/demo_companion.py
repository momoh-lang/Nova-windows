r"""عرض بصري للدب الأرجواني والبوابة على Windows حقيقي (يحتاج عينيك: الرسم لم يُشاهَد في بيئة التطوير).

    venv\Scripts\python.exe tests\windows_integration\demo_companion.py

يمرّ على: الحالات (idle/listening/thinking/working/speaking/error) ثم مهمة ناجحة ⇒ ✓ ⇒ بوابة ⇒ يختفي،
ثم استدعاء ⇒ بوابة ⇒ يخرج، ثم مهمة فاشلة ⇒ لا بوابة. لا ينفّذ أي أمر على جهازك.
أغلقه بزر «خروج» من كليك يمين أو Ctrl+C.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ["NOVA_TEST_MODE"] = "1"                         # لا أوامر حقيقية
os.environ.setdefault("NOVA_HOME", str(Path(os.environ.get("TEMP", ".")) / "nova demo home"))

from PySide6.QtCore import QTimer                          # noqa: E402
from PySide6.QtWidgets import QApplication                 # noqa: E402

from app.character.states import NovaState                 # noqa: E402
from app.config.settings import Settings                   # noqa: E402
from app.ui.nova_window import NovaWindow                  # noqa: E402

app = QApplication(sys.argv)
st = Settings()
st.save = lambda: None
w = NovaWindow(st)
w.show()

script = []
t = 500
for state in (NovaState.IDLE, NovaState.LISTENING, NovaState.THINKING, NovaState.EXECUTING, NovaState.SPEAKING, NovaState.ERROR):
    script.append((t, lambda s=state: (print("state:", s.value), w.set_state(s))))
    t += 1800
script.append((t, lambda: (print("task SUCCESS -> expect check mark, portal, bear enters, window hides"), w._on_task_outcome("success"))))
t += 9000
script.append((t, lambda: (print("summon -> expect portal, bear emerges"), w.summon_companion())))
t += 5000
script.append((t, lambda: (print("task FAILED -> expect NO portal"), w._on_task_outcome("failed"), w.set_state(NovaState.ERROR))))
t += 3000
script.append((t, lambda: (print("done. Check the list in README (Visual checklist). Close from the right-click menu."))))
for ms, fn in script:
    QTimer.singleShot(ms, fn)
sys.exit(app.exec())
