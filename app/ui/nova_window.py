import os
import random
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QActionGroup, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QLabel, QInputDialog, QLayout, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from app.audio.audio_manager import AudioManager
from app.audio.microphone import list_input_devices
from app.character.character_widget import CharacterWidget
from app.character.companion import CompanionLifecycle, CompanionPhase
from app.character.teddy_widget import TeddyCharacterWidget
from app.character.states import NovaState, STATE_LABELS_AR
from app.config.languages import (
    all_languages, get_language, installed_vosk_models, wake_capable_languages, wake_phrase_for,
)
from app.config.settings import MAX_AUTO_LANGUAGES, SIZE_RANGE, Settings
from app.config.secrets import has_secret
from app.ui.assistant_bridge import AssistantBridge
from app.utils.geometry import clamp_position, random_target
from app.utils.levels import level_bar
from app.utils import startup
from app.utils.logger import get_logger

log = get_logger("nova.window")

MIN_SIZE, MAX_SIZE = SIZE_RANGE          # نفس نطاق الإعدادات (80–500): كان 120 هنا فيلغي «أصغر»
CLICK_MOVE_LIMIT = 5      # أقل من 5 بكسل حركة = نقرة وليس سحب
MAX_SHOWN_CHARS = 70      # النص الأطول يُقصّ في الفقاعة فقط (النص الكامل يصل للكود)

STYLE = """
#bubble {
    background: rgba(22, 16, 48, 215);
    border: 1px solid rgba(160, 120, 255, 150);
    border-radius: 14px;
}
QLabel { color: #EFE8FF; font-family: 'Segoe UI'; }
#stateLabel { font-size: 12px; font-weight: 600; color: #B9A2FF; }
#textLabel { font-size: 12px; }
#stopBtn { background: #D32F2F; color: white; font-weight: 700; border: 2px solid #FF8A80;
           border-radius: 10px; padding: 3px 14px; font-family: 'Segoe UI'; font-size: 12px; }
#stopBtn:hover { background: #F44336; }
#eyeLabel { color: #FFD54F; font-size: 11px; font-family: 'Segoe UI'; background: rgba(30,20,60,190);
            border-radius: 8px; padding: 1px 8px; }
"""


class NovaWindow(QWidget):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._drag_offset = None
        self._demo_index = 0
        self._press_pos = None
        self._wake_command = False      # الاستماع الحالي جاء بعد كلمة التنبيه؟
        self._settings_dialog = None
        self._level_text = ""

        self.setWindowTitle("NOVA")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(STYLE)

        # --- الفقاعة (الحالة + النص) ---
        self.bubble = QFrame()
        self.bubble.setObjectName("bubble")
        bl = QVBoxLayout(self.bubble)
        bl.setContentsMargins(12, 8, 12, 8)
        bl.setSpacing(2)
        self.state_label = QLabel("")
        self.state_label.setObjectName("stateLabel")
        self.text_label = QLabel("")
        self.text_label.setObjectName("textLabel")
        self.text_label.setWordWrap(True)
        bl.addWidget(self.state_label)
        bl.addWidget(self.text_label)
        self.bubble.hide()

        self.bubble_area = QWidget()
        self.bubble_area.setFixedHeight(100)
        ba = QVBoxLayout(self.bubble_area)
        ba.setContentsMargins(0, 0, 0, 0)
        ba.addWidget(self.bubble, 0, Qt.AlignBottom | Qt.AlignHCenter)

        # --- زر الإيقاف الطارئ (يظهر فقط أثناء التفكير/التنفيذ) ---
        self.stop_btn = QPushButton("⏹ STOP")
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.setFocusPolicy(Qt.NoFocus)
        self.stop_btn.clicked.connect(self.emergency_stop)
        self.stop_btn.hide()

        # --- مؤشر Screen Awareness: يظهر طالما الميزة مفعّلة (لا التقاط بلا علمك) ---
        self.eye_label = QLabel("👁 Screen Awareness ON")
        self.eye_label.setObjectName("eyeLabel")
        self.eye_label.setVisible(bool(settings.screen_awareness_enabled))

        # --- الشخصية (الدب الجديد افتراضيًا، والقديم من الإعدادات) ---
        self.character = (TeddyCharacterWidget() if settings.character_style == "teddy"
                          else CharacterWidget())
        self.character.set_low_performance_mode(settings.low_performance_mode)
        if isinstance(self.character, TeddyCharacterWidget):
            self.character.set_look(settings.character_look)
        self._activity_lines = []
        self._activity_view = None
        self._anim = None
        self._speaking = False
        self._confirm_box = None
        self._awaiting_answer = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(0)
        root.setSizeConstraint(QLayout.SetFixedSize)
        root.addWidget(self.bubble_area, 0, Qt.AlignHCenter)
        root.addWidget(self.stop_btn, 0, Qt.AlignHCenter)
        root.addWidget(self.eye_label, 0, Qt.AlignHCenter)
        root.addWidget(self.character, 0, Qt.AlignHCenter)

        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(self.bubble.hide)

        self._demo_timer = QTimer(self)
        self._demo_timer.setInterval(2500)
        self._demo_timer.timeout.connect(self._demo_next)

        self._error_timer = QTimer(self)
        self._error_timer.setSingleShot(True)
        self._error_timer.timeout.connect(self._recover_from_error)

        # --- الصوت (Phase 2 + 3 + 3.5): كله عبر AudioManager ---
        self.audio = AudioManager(settings, self)
        self.voice = self.audio.voice          # للتوافق مع الكود القديم
        self.wake = self.audio.wake
        au = self.audio
        au.listening_started.connect(self._on_listening_started)
        au.processing_started.connect(self._on_processing_started)
        au.text_recognized.connect(self._on_text_recognized)
        au.level_changed.connect(self._on_level)
        au.idle.connect(self._sync_rest_state)
        au.wake_armed.connect(self._sync_rest_state)
        au.wake_detected.connect(self._on_wake_detected)
        au.notice.connect(self.show_message)
        au.problem.connect(self._show_error)

        # --- المساعد (Phase 4): الأوامر مطفأة افتراضيًا، فسلوك 3.5 كما هو حتى تفعّلها ---
        self.bridge = AssistantBridge(settings, self.audio, self)
        br = self.bridge
        br.state_changed.connect(self._on_assistant_state)
        br.replied.connect(self._on_assistant_reply)
        br.confirm_requested.connect(self._ask_confirmation)
        br.activity.connect(self._on_activity_line)
        br.speaking_started.connect(self._on_speaking_started)
        br.speaking_finished.connect(self._on_speaking_finished)
        br.stop_triggered.connect(self._on_stop_triggered)
        br.stop_unconfirmed.connect(lambda msg: self.show_message(msg, 6000))
        br.screen_capture.connect(self._on_screen_capture)
        br.question_asked.connect(self._on_question)
        br.task_outcome.connect(self._on_task_outcome)
        self._init_companion()

        self._roam_timer = QTimer(self)
        self._roam_timer.setInterval(25000)
        self._roam_timer.timeout.connect(self._roam_step)
        if settings.roam_enabled:
            self._roam_timer.start()

        self._apply_flags()
        self._apply_size()
        self._place_initial()

        QTimer.singleShot(1000, self.audio.startup)

    # ---------- الرفيق والبوابة الأرجوانية ----------
    def _init_companion(self):
        """الدب يدخل البوابة فقط بعد مهمة نُفِّذت ونجحت فعلًا، ويخرج منها عند الاستدعاء.
        الشخصية القديمة (orb) لا تملك رسم بوابة، فنعطّل البوابة معها بدل أن يختفي بلا مشهد."""
        has_art = isinstance(self.character, TeddyCharacterWidget)
        animations = bool(self.settings.companion_animations) and not os.environ.get("NOVA_NO_ANIMATION")
        try:
            if QGuiApplication.platformName() in ("offscreen", "minimal"):
                animations = False
        except Exception:
            animations = False
        self._portal_ready = False
        self._portal_retries = 0
        self._portal_last = 0.0
        self.companion = CompanionLifecycle(
            animations=animations,
            portal_enabled=bool(self.settings.companion_portal) and has_art,
            on_hidden=self._on_companion_hidden,
            on_visible=self._on_companion_show_window,
        )
        self._portal_timer = QTimer(self)
        self._portal_timer.setInterval(33 if self.settings.low_performance_mode else 16)
        self._portal_timer.timeout.connect(self._companion_tick)

    def _start_companion_timer(self):
        self._portal_last = time.monotonic()
        if not self._portal_timer.isActive():
            self._portal_timer.start()

    def _companion_tick(self):
        now = time.monotonic()
        dt, self._portal_last = now - self._portal_last, now
        try:
            self.companion.advance(dt)
            frame = self.companion.frame()
            if isinstance(self.character, TeddyCharacterWidget):
                animating = frame.phase in (CompanionPhase.ENTERING, CompanionPhase.EMERGING)
                self.character.set_companion_frame(frame if animating else None)
        except Exception:
            log.exception("companion animation failed; showing the bear normally")
            self.companion = CompanionLifecycle(animations=False, portal_enabled=False)
            self._portal_timer.stop()
            self.show()
        if not self.companion.is_animating():
            self._portal_timer.stop()

    def _on_companion_hidden(self):
        self.bubble.hide()
        self.hide()

    def _on_companion_show_window(self):
        self.show()
        self.raise_()

    def _on_task_outcome(self, outcome: str):
        if outcome == "success":
            self._portal_ready = True
            self._portal_retries = 0
            QTimer.singleShot(700, self._maybe_start_portal)
        else:                                   # failed | cancelled: لا بوابة ولا احتفال
            self._portal_ready = False
            self.companion.task_failed()

    def _maybe_start_portal(self):
        if not self._portal_ready:
            return
        busy = (self._speaking or self.bridge.is_busy() or self._awaiting_answer
                or self.audio.is_listening_active() or self._confirm_box is not None)
        if busy:
            self._portal_retries += 1
            if self._portal_retries <= 20:      # ننتظر انتهاء الكلام/الاستماع ثم نعيد المحاولة
                QTimer.singleShot(500, self._maybe_start_portal)
            return
        self._portal_ready = False
        if self.companion.task_completed(verified=True):
            if hasattr(self.character, "flash_done"):
                self.character.flash_done(1.4)
            self._start_companion_timer()

    def summon_companion(self):
        """يُستدعى عند كلمة التنبيه أو أمر جديد أو Tray: يفتح بوابة ويخرج الدب."""
        self._portal_ready = False
        if self.companion.summon():
            self._start_companion_timer()
        elif not self.isVisible() and self.companion.phase == CompanionPhase.VISIBLE:
            self.show()                          # اختفى بوسيلة أخرى: أظهره فقط
            self.raise_()

    def hide_companion(self):
        """إخفاء يدوي (أمر المستخدم) بلا بوابة؛ يبقى NOVA في الـTray."""
        self._portal_ready = False
        self.companion.hide_now()

    # ---------- إعداد النافذة ----------
    def _apply_flags(self):
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.settings.always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        if self.settings.click_through:
            flags |= Qt.WindowTransparentForInput
        was_visible = self.isVisible()
        old_pos = self.pos()
        self.setWindowFlags(flags)
        if was_visible:
            self.show()
            self.move(old_pos)

    def _apply_size(self):
        size = max(MIN_SIZE, min(MAX_SIZE, int(self.settings.character_size)))
        self.settings.character_size = size
        bubble_w = max(size, 260)
        self.character.setFixedSize(size, size)
        self.bubble.setFixedWidth(bubble_w)
        self.text_label.setFixedWidth(bubble_w - 24)
        self.bubble_area.setFixedWidth(bubble_w)
        self.layout().invalidate()
        self.layout().activate()

    @staticmethod
    def _screen_rects():
        rects = []
        for sc in QGuiApplication.screens() or []:
            g = sc.availableGeometry()
            rects.append((g.left(), g.top(), g.width(), g.height()))
        return rects

    def _place_initial(self):
        """مكان البداية: المحفوظ لو ما زال ظاهرًا على شاشة موجودة، وإلا الزاوية السفلية اليمنى (بعد فصل شاشة مثلًا)."""
        self.adjustSize()
        pos = clamp_position(self.settings.pos_x, self.settings.pos_y,
                             self.width(), self.height(), self._screen_rects())
        if pos is not None:                      # None = لا توجد شاشات (بيئة بدون عرض): نترك النظام يقرر
            self.move(*pos)

    # ---------- واجهة عامة (المراحل القادمة هتستخدمها) ----------
    def set_state(self, state: NovaState):
        self.character.set_state(state)
        self._show_bubble("", 2200)

    def show_message(self, text: str, ms: int = 4000):
        self._show_bubble(text, ms)

    def report_error(self, message: str):
        self._show_error(f"حصل خطأ: {message}", 6000)

    def show_voice_error(self, message: str):
        self._show_error(message, 5000)

    def _show_error(self, text: str, ms: int):
        self.set_state(NovaState.ERROR)
        self.show_message(text, ms)
        self._error_timer.start(ms)   # ERROR → IDLE تلقائيًا

    def _recover_from_error(self):
        if self.character.state() == NovaState.ERROR:
            self.character.set_state(self._rest_state())

    def _show_bubble(self, text: str, ms: int):
        st = self.character.state()
        self.state_label.setText(f"NOVA · {STATE_LABELS_AR[st]}")
        self._level_text = ""
        self.text_label.setText(text)
        self.text_label.setVisible(bool(text))
        self.bubble.show()
        self._bubble_timer.start(ms)

    # ---------- الصوت ----------
    def _rest_state(self) -> NovaState:
        """حالة الراحة: SLEEPING لو NOVA تنتظر كلمة التنبيه، وإلا IDLE."""
        st = self.settings
        if st.wake_word_enabled and not st.privacy_mode and self.wake.is_running():
            return NovaState.SLEEPING
        return NovaState.IDLE

    def _sync_rest_state(self):
        """يعيد الشخصية لحالة الراحة بدون لمس الفقاعة (حتى لا تُمسح الرسائل)."""
        if self.audio.is_listening_active():
            return
        if self.character.state() == NovaState.ERROR:
            return                      # مؤقّت الخطأ سيعيدها بنفسه
        self.character.set_state(self._rest_state())

    def toggle_listening(self):
        """الاستماع اليدوي (يعمل حتى لو كلمة التنبيه مطفأة، ويتوقف في Privacy Mode)."""
        if not self.audio.is_listening_active() and not self.settings.privacy_mode:
            if self._demo_timer.isActive():
                self._demo_timer.stop()   # التشغيل التلقائي يتعارض مع الاستماع
            self._wake_command = False
        self.audio.toggle_listening()

    def _on_listening_started(self, command_mode: bool):
        self._wake_command = command_mode
        self._error_timer.stop()
        self.set_state(NovaState.LISTENING)
        self.show_message("نعم؟ أنا أستمع..." if command_mode else "أنا أستمع...", 30000)

    def _on_processing_started(self):
        self._level_text = ""
        self.set_state(NovaState.THINKING)
        self.show_message("أحوّل كلامك إلى نص...", 20000)

    def _on_level(self, level: float):
        if self.character.state() != NovaState.LISTENING or not self.bubble.isVisible():
            return
        bar = level_bar(level) if level > 0 else ""
        text = f"NOVA · {STATE_LABELS_AR[NovaState.LISTENING]}  {bar}".rstrip()
        if text != self.state_label.text():
            self.state_label.setText(text)

    def _on_text_recognized(self, text: str, language: str):
        if self.bridge.wants(text):               # Phase 4: الأوامر مفعّلة (أو عبارة إيقاف)
            self.show_message(f"قلت: {text[:MAX_SHOWN_CHARS]}", 4000)
            self.bridge.submit(text)
            return
        # الأوامر مطفأة: نعرض النص فقط (سلوك Phase 3.5)
        self.set_state(self._rest_state())
        shown = text if len(text) <= MAX_SHOWN_CHARS else text[: MAX_SHOWN_CHARS - 1] + "…"
        message = f"قلت: {shown}"
        lang = get_language(language)
        if self.settings.language_mode == "auto" and lang is not None:
            message += f"\n🌐 Detected Language: {lang.label}"
        self.show_message(message, 8000)

    def _on_wake_detected(self, language: str):
        self.summon_companion()
        self._wake_command = True
        self._error_timer.stop()
        self.set_state(NovaState.LISTENING)
        self.show_message("نعم؟", 3000)

    # ---------- كلمة التنبيه / Privacy ----------
    def set_wake_word_enabled(self, value: bool):
        self.audio.set_wake_enabled(value)

    def set_privacy_mode(self, value: bool):
        self.audio.set_privacy(value)

    def open_settings(self):
        from app.ui.settings_dialog import SettingsDialog
        if self._settings_dialog is None:
            self._settings_dialog = SettingsDialog(self.settings, self.audio)
        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()

    def open_settings_and_test_mic(self):
        self.open_settings()
        self._settings_dialog._on_test()

    # ---------- إعدادات اللغة والتنبيه ----------
    def set_language_mode(self, mode: str):
        self.settings.language_mode = mode
        self.settings.save()
        self.show_message("اكتشاف اللغة تلقائيًا." if mode == "auto" else "اللغة: يدوي.", 2500)

    def set_microphone(self, name):
        self.settings.microphone_name = name
        self.settings.save()
        self.audio.request_wake_restart()
        self.show_message("تم تغيير الميكروفون." if name else "الميكروفون: الافتراضي.", 2500)

    def set_language(self, code: str):
        lang = get_language(code)
        if lang is None:
            return
        self.settings.stt_language = code
        self.settings.language_mode = "manual"
        self.settings.save()
        self.show_message(f"لغة الكلام (يدوي): {lang.label}", 2500)

    def toggle_auto_language(self, code: str, checked: bool):
        langs = list(self.settings.auto_languages)
        if checked and code not in langs:
            if len(langs) >= MAX_AUTO_LANGUAGES:
                self.show_message(f"الحد الأقصى {MAX_AUTO_LANGUAGES} لغات (كل لغة = طلب إنترنت).", 3500)
                return
            langs.append(code)
        elif not checked and code in langs:
            if len(langs) == 1:
                self.show_message("لازم تبقى لغة واحدة على الأقل.", 2500)
                return
            langs.remove(code)
        self.settings.auto_languages = langs
        self.settings.save()

    def toggle_wake_language(self, code: str, checked: bool):
        langs = list(self.settings.wake_languages)
        if checked and code not in langs:
            langs.append(code)
        elif not checked and code in langs:
            if len(langs) == 1:
                self.show_message("لازم تبقى لغة واحدة على الأقل.", 2500)
                return
            langs.remove(code)
        self.settings.wake_languages = langs
        self.settings.save()
        self.audio.request_wake_restart()

    def set_wake_sensitivity(self, level: str):
        self.settings.wake_sensitivity = level
        self.settings.save()
        self.audio.request_wake_restart()
        self.show_message({"low": "الحساسية: منخفضة", "medium": "الحساسية: متوسطة",
                           "high": "الحساسية: عالية"}.get(level, ""), 2500)

    def set_start_wake_with_nova(self, value: bool):
        self.settings.start_wake_with_nova = bool(value)
        self.settings.save()

    def set_command_timeout(self, seconds: float):
        self.settings.command_timeout_seconds = float(seconds)
        self.settings.save()
        self.show_message(f"مهلة الأمر: {int(seconds)} ثواني", 2500)

    def set_persona(self, persona_id: str):
        if self.bridge.set_persona(persona_id):
            persona = self.bridge.personas.get(persona_id)
            self.show_message(f"الشخصية الحالية: {persona.name}", 3000)

    def set_voice_profile(self, profile_id: str):
        if self.bridge.set_voice_profile(profile_id):
            profile = self.bridge.voice_profiles.get(profile_id)
            self.show_message(f"الصوت الحالي: {profile.name}", 3000)

    def set_allow_cloud_wake(self, allowed: bool):
        self.settings.allow_cloud_wake_word = bool(allowed)
        self.settings.save()
        if allowed:
            self.show_message("تنبيه: الجمل القصيرة أثناء الانتظار ستُرسل إلى Google "
                              "إذا لم يوجد نموذج Offline.", 6000)
        self.audio.request_wake_restart()

    def shutdown_voice(self):
        self.bridge.shutdown()
        self.audio.shutdown()

    # ---------- المساعد (Phase 4) ----------
    def emergency_stop(self):
        """زر STOP / نقرة على الدب / Esc داخل النافذة. التقرير النهائي يأتي من المساعد بعد التوقف فعلًا."""
        busy = self.bridge.stop_now("button")
        if busy:
            self.show_message("طلبت الإيقاف… سأخبرك بما حدث فعلًا.", 5000)
        else:
            self.stop_btn.hide()
            self.character.set_state(self._rest_state())
            self.show_message("لا يوجد شيء يعمل الآن.", 2500)

    def _on_stop_triggered(self, reason: str):
        """يصل من أي مصدر إيقاف (زر، صوت، Esc العام، ركن الماوس): نغلق حوار التأكيد ونحدّث الواجهة."""
        box = self._confirm_box
        if box is not None:
            try:
                box.reject()
            except Exception:
                pass
        self._awaiting_answer = False
        if reason in ("escape", "failsafe-corner"):
            self.show_message("طلبت الإيقاف ⏹ (" + ("Esc" if reason == "escape" else "ركن الشاشة") + ")", 5000)

    def _on_screen_capture(self, kind: str):
        names = {"ui-automation": "أفحص عناصر النافذة الحالية", "ocr": "OCR على الشاشة", "screenshot": "ألتقط لقطة شاشة"}
        self.show_message("👁 " + names.get(kind, "أفحص الشاشة") + " (بطلبك)", 3000)

    def _on_question(self, text: str):
        """سؤال توضيحي: بعد انتهاء الكلام (لو TTS) نفتح الميكروفون ليسمع الإجابة."""
        self._awaiting_answer = True
        if not self._speaking:
            QTimer.singleShot(600, self._listen_for_answer)

    def _listen_for_answer(self):
        if self._awaiting_answer and not self.settings.privacy_mode and not self.audio.is_listening_active():
            self._awaiting_answer = False
            self.audio.toggle_listening()

    def _on_assistant_state(self, state: str):
        if state in ("thinking", "executing"):
            self._portal_ready = False
            self.companion.task_started()
            if self.companion.is_hidden():
                self.summon_companion()
        if state == "thinking":
            self.set_state(NovaState.THINKING)
            self.stop_btn.show()
        elif state == "executing":
            self.set_state(NovaState.EXECUTING)
            self.show_message("بنفّذ… (اضغط STOP أو قل «نوفا وقف» للإيقاف)", 60000)
            self.stop_btn.show()
        else:
            self.stop_btn.hide()
            if not self._speaking:
                self.character.set_state(self._rest_state())

    def _on_assistant_reply(self, text: str, success: bool):
        self.stop_btn.hide()
        if not text:
            self.character.set_state(self._rest_state())
            return
        if not success and self.character.state() != NovaState.SPEAKING:
            self.character.set_state(self._rest_state())
        if success and hasattr(self.character, "flash_done"):
            self.character.flash_done()
        shown = text if len(text) <= 160 else text[:159] + "…"
        self.show_message(shown, 9000)

    def _on_speaking_started(self):
        self._speaking = True
        self.character.set_state(NovaState.SPEAKING)

    def _on_speaking_finished(self):
        self._speaking = False
        if self._awaiting_answer:
            QTimer.singleShot(400, self._listen_for_answer)
        if not self.bridge.is_busy():
            self.character.set_state(self._rest_state())
        if self._portal_ready:
            QTimer.singleShot(500, self._maybe_start_portal)

    def _ask_confirmation(self, prompt: str):
        box = QMessageBox(self)
        box.setWindowTitle("NOVA — تأكيد")
        box.setIcon(QMessageBox.Warning)
        box.setText("هل تسمح لـNOVA بتنفيذ هذا؟")
        box.setInformativeText(prompt)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)          # الافتراضي: لا
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._confirm_box = box
        try:
            answer = box.exec() == QMessageBox.Yes
        finally:
            self._confirm_box = None
        self.bridge.answer_confirm(answer)

    def _on_activity_line(self, line: str):
        self._activity_lines.append(line)
        del self._activity_lines[:-300]
        if self._activity_view is not None and self._activity_view.isVisible():
            self._activity_view.appendPlainText(line)

    def open_activity_log(self):
        if self._activity_view is None:
            dlg = QDialog()
            dlg.setWindowTitle("NOVA — Activity Log")
            dlg.resize(560, 360)
            lay = QVBoxLayout(dlg)
            view = QPlainTextEdit()
            view.setReadOnly(True)
            clear = QPushButton("مسح العرض")
            clear.clicked.connect(lambda: (self._activity_lines.clear(), view.clear()))
            lay.addWidget(view)
            lay.addWidget(clear)
            self._activity_dialog, self._activity_view = dlg, view
        self._activity_view.setPlainText("\n".join(self._activity_lines))
        self._activity_dialog.show()
        self._activity_dialog.raise_()

    def set_commands_enabled(self, value: bool):
        self.settings.commands_enabled = bool(value)
        self.settings.save()
        self.show_message("الأوامر شغّالة ✅ NOVA ستنفّذ ما تقوله ضمن الصلاحيات المفعّلة." if value
                          else "الأوامر مطفأة: NOVA تعرض ما تسمعه فقط.", 5000)

    def set_permission(self, key: str, value: bool):
        self.settings.permissions[key] = bool(value)
        self.settings.save()

    def set_flag(self, name: str, value: bool):
        setattr(self.settings, name, bool(value))
        self.settings.save()
        if name == "low_performance_mode":
            self.character.set_low_performance_mode(bool(value))
            self._portal_timer.setInterval(33 if value else 16)
        if name == "roam_enabled":
            self._roam_timer.start() if value else self._roam_timer.stop()
        if name == "tts_enabled" and not value:
            self.bridge.tts.stop()
        if name == "screen_awareness_enabled":
            self.eye_label.setVisible(bool(value))
        if name == "global_escape_stop":
            self.bridge.core.escape.enabled = bool(value)

    def set_companion_option(self, name: str, value: bool):
        setattr(self.settings, name, bool(value))
        self.settings.save()
        self.companion.portal_enabled = bool(self.settings.companion_portal) and isinstance(
            self.character, TeddyCharacterWidget)
        self.companion.animations = bool(self.settings.companion_animations) and not os.environ.get("NOVA_NO_ANIMATION")

    def set_start_with_windows(self, value: bool):
        ok = startup.enable() if value else startup.disable()
        self.show_message(("سيبدأ NOVA مع Windows (في الـTray). يمكنك إيقافه من هنا أو من Task Manager ← Startup."
                           if value else "لن يبدأ NOVA مع Windows.") if ok
                          else "تعذر تغيير إعداد التشغيل مع Windows.", 6000)

    def set_persistent_memory(self, value: bool):
        self.settings.persistent_memory_enabled = bool(value)
        self.settings.save()
        self.bridge.core.memory.set_enabled(bool(value))
        self.show_message("الذاكرة الدائمة مفعّلة: لن أحفظ إلا ما تطلبه («تذكّر أن…»)، ولا أحفظ كلمات المرور أو المفاتيح."
                          if value else "الذاكرة الدائمة مطفأة (ما حُفظ سابقًا لا يُستخدم ويمكنك حذفه).", 7000)

    def open_memory_dialog(self):
        """يعرض الذاكرة الدائمة للفحص والحذف (والتعديل بالأمر الصوتي/النصي)."""
        mem = self.bridge.core.memory
        box = QMessageBox(self)
        box.setWindowTitle("ذاكرة NOVA الدائمة")
        items = mem.list()
        if not mem.enabled:
            box.setText("الذاكرة الدائمة مطفأة. فعّلها من القائمة أولًا. (يمكنك حذف الملف المحفوظ من الزر أدناه.)")
        else:
            box.setText("\n".join(f"[{i.id}] {i.text}" for i in items) or "لا توجد عناصر محفوظة.")
        wipe = box.addButton("حذف كل الذاكرة", QMessageBox.DestructiveRole)
        box.addButton("إغلاق", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is wipe:
            n = mem.clear()
            self.show_message(f"حُذف {n} عنصر من الذاكرة.", 4000)

    def set_ai_provider(self, enabled: bool):
        if enabled and not has_secret("OPENAI_API_KEY"):
            self.show_message("ضع OPENAI_API_KEY في ملف .env أولًا (انظر README). الأوامر المحلية تعمل بدونه.", 7000)
            enabled = False
        self.settings.ai_provider = "openai" if enabled else "rules"
        self.settings.save()
        if enabled:
            self.show_message("الفهم الحرّ مفعّل: نص طلبك (وليس صوتك) يُرسل إلى OpenAI عند عدم فهمي محليًا.", 7000)

    def set_ollama_provider(self, enabled: bool):
        self.settings.ai_provider = "ollama" if enabled else "rules"
        self.settings.save()
        if enabled:
            self.show_message(f"الفهم المحلي مفعّل عبر Ollama باستخدام النموذج {self.settings.ollama_model}. "
                              "يجب تشغيل Ollama وتثبيت النموذج يدويًا.", 7000)

    def set_ollama_model(self):
        model, accepted = QInputDialog.getText(
            self, "نموذج Ollama", "اسم النموذج المحلي (مثل llama3 أو qwen2.5:3b):",
            text=self.settings.ollama_model)
        model = (model or "").strip()
        if not accepted:
            return
        if not model or len(model) > 200:
            self.show_message("اسم نموذج Ollama غير صالح.", 5000)
            return
        self.settings.ollama_model = model
        self.settings.save()
        self.show_message(f"تم حفظ نموذج Ollama: {model}. لم يتم التحقق من تثبيته.", 5000)

    def set_character_look(self, look: str):
        """مظهر الدب: من الصورة المرجعية / 3D مخبوز / مرسوم بالكود. يُطبَّق فورًا ويُحفظ."""
        self.settings.character_look = look
        self.settings.save()
        if isinstance(self.character, TeddyCharacterWidget):
            self.character.set_look(self.settings.character_look)

    def set_character_style(self, style: str):
        self.settings.character_style = style
        self.settings.save()
        self.show_message("أعد تشغيل NOVA لتطبيق شكل الشخصية.", 4000)

    def pause_companion(self):
        """إخفاء الدب مؤقتًا (يبقى في الـTray)."""
        self.hide_companion()

    def _roam_step(self):
        """يتحرك الدب بهدوء إلى مكان عشوائي — فقط وهو في حالة الراحة وغير مسحوب."""
        if (not self.isVisible() or self._drag_offset is not None or self.bridge.is_busy()
                or self.audio.is_listening_active() or self.character.state() not in
                (NovaState.IDLE, NovaState.SLEEPING)):
            return
        target = random_target(self._screen_rects(), self.width(), self.height(), random.randint)
        if target is None:
            return
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(2800)
        anim.setStartValue(self.pos())
        anim.setEndValue(QPoint(*target))
        anim.setEasingCurve(QEasingCurve.InOutQuad)
        if hasattr(self.character, "set_moving"):
            self.character.set_moving(True)

        def done():
            if hasattr(self.character, "set_moving"):
                self.character.set_moving(False)
            self.settings.pos_x, self.settings.pos_y = self.x(), self.y()
            self.settings.save()
        anim.finished.connect(done)
        self._anim = anim
        anim.start()

    def _add_assistant_menu(self, menu: QMenu):
        st = self.settings
        m = menu.addMenu("المساعد (أوامر وتحكم)")
        a = m.addAction("تنفيذ الأوامر ON / OFF")
        a.setCheckable(True)
        a.setChecked(st.commands_enabled)
        a.triggered.connect(self.set_commands_enabled)
        a = m.addAction("⏹ STOP (إيقاف طارئ)")
        a.triggered.connect(self.emergency_stop)
        a = m.addAction("Activity Log…")
        a.triggered.connect(self.open_activity_log)
        m.addSeparator()
        labels = {"open_apps": "فتح البرامج", "close_apps": "إغلاق البرامج (مع تأكيد)", "web": "الويب والبحث",
                  "files": "فتح الملفات والمجلدات", "delete_files": "حذف الملفات (مع تأكيد)",
                  "keyboard": "الكيبورد", "mouse": "الماوس", "windows": "النوافذ",
                  "screenshots": "لقطات الشاشة", "system_commands": "أوامر النظام (مع تأكيد)"}
        pm = m.addMenu("الصلاحيات")
        for key, label in labels.items():
            pa = pm.addAction(label)
            pa.setCheckable(True)
            pa.setChecked(bool(st.permissions.get(key)))
            pa.triggered.connect(lambda checked, k=key: self.set_permission(k, checked))
        m.addSeparator()
        ai = m.addAction("فهم حرّ بالذكاء الاصطناعي (OpenAI — اختياري)")
        ai.setCheckable(True)
        ai.setChecked(st.ai_provider == "openai")
        ai.triggered.connect(self.set_ai_provider)
        ollama = m.addAction("فهم حرّ محلي (Ollama — اختياري)")
        ollama.setCheckable(True)
        ollama.setChecked(st.ai_provider == "ollama")
        ollama.triggered.connect(self.set_ollama_provider)
        model_action = m.addAction("تغيير نموذج Ollama المحلي…")
        model_action.triggered.connect(self.set_ollama_model)
        personas_menu = m.addMenu("الشخصيات والأصوات")
        persona_menu = personas_menu.addMenu("الشخصية")
        for persona in self.bridge.personas.list():
            pa = persona_menu.addAction(persona.name)
            pa.setCheckable(True)
            pa.setChecked(self.settings.active_persona_id == persona.id)
            pa.triggered.connect(lambda checked=False, pid=persona.id: self.set_persona(pid))
        voice_menu = personas_menu.addMenu("ملف الصوت")
        for profile in self.bridge.voice_profiles.list():
            va = voice_menu.addAction(profile.name)
            va.setCheckable(True)
            va.setChecked(self.settings.active_voice_profile_id == profile.id)
            va.triggered.connect(lambda checked=False, vid=profile.id: self.set_voice_profile(vid))
        for name, label in (("tts_enabled", "NOVA تتكلم (TTS)"),
                            ("global_escape_stop", "Esc يوقف التنفيذ (حتى خارج NOVA)"),
                            ("screen_awareness_enabled", "Screen Awareness (عند الطلب فقط)"),
                            ("screen_ocr_enabled", "OCR المحلي (يحتاج Tesseract)"),
                            ("game_assistant_enabled", "Game Assistant"),
                            ("roam_enabled", "الدب يتجوّل على سطح المكتب")):
            fa = m.addAction(label)
            fa.setCheckable(True)
            fa.setChecked(bool(getattr(st, name)))
            fa.triggered.connect(lambda checked, n=name: self.set_flag(n, checked))
        m.addSeparator()
        mem = m.addAction("الذاكرة الدائمة (اختيارية — مطفأة افتراضيًا)")
        mem.setCheckable(True)
        mem.setChecked(bool(st.persistent_memory_enabled))
        mem.triggered.connect(self.set_persistent_memory)
        a = m.addAction("عرض/حذف الذاكرة المحفوظة…")
        a.triggered.connect(self.open_memory_dialog)
        a = m.addAction("تشغيل NOVA مع Windows")
        a.setCheckable(True)
        a.setEnabled(startup.is_supported())
        a.setChecked(startup.is_enabled())
        a.triggered.connect(self.set_start_with_windows)
        lm = m.addMenu("مظهر الدب")
        for look, label in (("reference", "من الصورة المرجعية (الأقرب)"), ("rendered", "3D مُصيَّر بحركة كاملة"),
                            ("drawn", "مرسوم بالكود")):
            la = lm.addAction(label)
            la.setCheckable(True)
            la.setChecked(st.character_look == look)
            la.triggered.connect(lambda checked=False, v=look: self.set_character_look(v))
        sm = m.addMenu("شكل الشخصية")
        for style, label in (("teddy", "دب روبوت 🧸"), ("orb", "الكرة (القديم)")):
            sa = sm.addAction(label)
            sa.setCheckable(True)
            sa.setChecked(st.character_style == style)
            sa.triggered.connect(lambda checked=False, v=style: self.set_character_style(v))

    # ---------- التحكم ----------
    def toggle_visibility(self):
        if self.isVisible() and not self.companion.is_hidden():
            self.hide_companion()
        else:
            self.summon_companion()

    def set_always_on_top(self, value: bool):
        self.settings.always_on_top = bool(value)
        self.settings.save()
        self._apply_flags()

    def set_click_through(self, value: bool):
        self.settings.click_through = bool(value)
        self.settings.save()
        self._apply_flags()
        if value:
            self.show_message("وضع Click-through شغال. ارجع منه من أيقونة NOVA جنب الساعة.", 5000)

    def set_character_size(self, size: int):
        self.settings.character_size = size
        self._apply_size()
        self.settings.save()

    def set_demo(self, on: bool):
        if on:
            self._demo_index = 0
            self._demo_timer.start()
            self._demo_next()
        else:
            self._demo_timer.stop()
            self.set_state(self._rest_state())

    def _demo_next(self):
        states = list(NovaState)
        self.set_state(states[self._demo_index % len(states)])
        self._demo_index += 1

    def quit_app(self):
        self.shutdown_voice()
        self.settings.save()
        QApplication.instance().quit()

    # ---------- الماوس والكيبورد ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._press_pos = e.globalPosition().toPoint()
            self.setFocus()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and (e.buttons() & Qt.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, e):
        if self._drag_offset is not None:
            self._drag_offset = None
            self.settings.pos_x, self.settings.pos_y = self.x(), self.y()
            self.settings.save()
            moved = 0
            if self._press_pos is not None:
                moved = (e.globalPosition().toPoint() - self._press_pos).manhattanLength()
            self._press_pos = None
            if moved < CLICK_MOVE_LIMIT:
                if self.bridge.is_busy():
                    self.emergency_stop()         # نقرة أثناء التنفيذ = إيقاف طارئ
                else:
                    self.toggle_listening()   # نقرة على الشخصية = ابدأ/أوقف الاستماع

    def wheelEvent(self, e):
        step = 20 if e.angleDelta().y() > 0 else -20
        new_size = max(MIN_SIZE, min(MAX_SIZE, self.settings.character_size + step))
        self.set_character_size(new_size)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.emergency_stop()
            return
        if e.key() == Qt.Key_Space:
            self.toggle_listening()
            return
        idx = "1234567".find(e.text()) if e.text() else -1
        states = list(NovaState)
        if 0 <= idx < len(states):
            self.set_state(states[idx])

    def _add_voice_menus(self, menu: QMenu):
        st = self.settings

        # --- الميكروفون ---
        mic_menu = menu.addMenu("الميكروفون")
        group = QActionGroup(mic_menu)
        group.setExclusive(True)
        a = mic_menu.addAction("الافتراضي (Windows)")
        a.setCheckable(True)
        a.setChecked(st.microphone_name is None)
        a.triggered.connect(lambda checked=False: self.set_microphone(None))
        group.addAction(a)
        try:
            devices = list_input_devices()
        except Exception:
            log.exception("تعذر قراءة قائمة الميكروفونات")
            devices = []
        if not devices:
            na = mic_menu.addAction("لا يوجد ميكروفون")
            na.setEnabled(False)
        for dev in devices:
            da = mic_menu.addAction(dev.name)
            da.setCheckable(True)
            da.setChecked(st.microphone_name == dev.name)
            da.triggered.connect(lambda checked=False, n=dev.name: self.set_microphone(n))
            group.addAction(da)

        # --- لغة الكلام ---
        lang_menu = menu.addMenu("لغة الكلام")
        mgroup = QActionGroup(lang_menu)
        mgroup.setExclusive(True)
        for mode, title in (("auto", "اكتشاف تلقائي (Auto Detect)"), ("manual", "يدوي (Manual)")):
            ma = lang_menu.addAction(title)
            ma.setCheckable(True)
            ma.setChecked(st.language_mode == mode)
            ma.triggered.connect(lambda checked=False, m=mode: self.set_language_mode(m))
            mgroup.addAction(ma)
        lang_menu.addSeparator()

        manual_menu = lang_menu.addMenu("اللغة (يدوي)")
        lgroup = QActionGroup(manual_menu)
        lgroup.setExclusive(True)
        for lang in all_languages():
            la = manual_menu.addAction(lang.label)
            la.setCheckable(True)
            la.setChecked(st.stt_language == lang.code)
            la.triggered.connect(lambda checked=False, c=lang.code: self.set_language(c))
            lgroup.addAction(la)

        auto_menu = lang_menu.addMenu(f"لغات الاكتشاف التلقائي (حتى {MAX_AUTO_LANGUAGES})")
        for lang in all_languages():
            aa = auto_menu.addAction(lang.label)
            aa.setCheckable(True)
            aa.setChecked(lang.code in st.auto_languages)
            aa.triggered.connect(lambda checked, c=lang.code: self.toggle_auto_language(c, checked))

    def _add_wake_menu(self, menu: QMenu):
        st = self.settings
        wake_menu = menu.addMenu("كلمة التنبيه")

        on = wake_menu.addAction("Wake Word: ON / OFF")
        on.setCheckable(True)
        on.setChecked(st.wake_word_enabled)
        on.triggered.connect(self.set_wake_word_enabled)

        start = wake_menu.addAction("Start Wake Word with NOVA")
        start.setCheckable(True)
        start.setChecked(st.start_wake_with_nova)
        start.triggered.connect(self.set_start_wake_with_nova)
        wake_menu.addSeparator()

        sens_menu = wake_menu.addMenu("الحساسية")
        sgroup = QActionGroup(sens_menu)
        sgroup.setExclusive(True)
        for level, title in (("low", "منخفضة"), ("medium", "متوسطة"), ("high", "عالية")):
            sa = sens_menu.addAction(title)
            sa.setCheckable(True)
            sa.setChecked(st.wake_sensitivity == level)
            sa.triggered.connect(lambda checked=False, v=level: self.set_wake_sensitivity(v))
            sgroup.addAction(sa)

        to_menu = wake_menu.addMenu("مهلة الأمر بعد التنبيه")
        tgroup = QActionGroup(to_menu)
        tgroup.setExclusive(True)
        for sec in (3, 5, 7, 10):
            ta = to_menu.addAction(f"{sec} ثواني")
            ta.setCheckable(True)
            ta.setChecked(int(st.command_timeout_seconds) == sec)
            ta.triggered.connect(lambda checked=False, v=sec: self.set_command_timeout(v))
            tgroup.addAction(ta)

        langs_menu = wake_menu.addMenu("لغات كلمة التنبيه")
        installed = set(installed_vosk_models())
        for lang in wake_capable_languages(st.wake_phrases):
            tag = "  ✓ Offline" if lang.code in installed else ""
            wa = langs_menu.addAction(f"{lang.label} — {wake_phrase_for(lang.code, st.wake_phrases)}{tag}")
            wa.setCheckable(True)
            wa.setChecked(lang.code in st.wake_languages)
            wa.triggered.connect(lambda checked, c=lang.code: self.toggle_wake_language(c, checked))

        wake_menu.addSeparator()
        cloud = wake_menu.addAction("السماح بالتعرف السحابي (يرسل الصوت إلى Google)")
        cloud.setCheckable(True)
        cloud.setChecked(st.allow_cloud_wake_word)
        cloud.triggered.connect(self.set_allow_cloud_wake)

    def contextMenuEvent(self, e):
        menu = QMenu(self)

        a = menu.addAction("أوقف الاستماع" if self.voice.is_active() else "ابدأ الاستماع 🎤")
        a.setEnabled(not self.settings.privacy_mode)
        a.triggered.connect(self.toggle_listening)

        a = menu.addAction("Privacy Mode 🔒")
        a.setCheckable(True)
        a.setChecked(self.settings.privacy_mode)
        a.triggered.connect(self.set_privacy_mode)

        self._add_assistant_menu(menu)
        self._add_voice_menus(menu)
        self._add_wake_menu(menu)

        a = menu.addAction("Test Microphone 🎤")
        a.setEnabled(not self.settings.privacy_mode)
        a.triggered.connect(self.open_settings_and_test_mic)
        a = menu.addAction("Settings ⚙")
        a.triggered.connect(self.open_settings)
        menu.addSeparator()

        a = menu.addAction("إخفاء NOVA")
        a.triggered.connect(self.hide_companion)

        for name, label in (("companion_portal", "البوابة الأرجوانية بعد اكتمال المهمة"),
                            ("companion_animations", "حركات البوابة (أطفئها لو الجهاز بطيء)"),
                            ("low_performance_mode", "وضع الأداء المنخفض (رسم أقل استهلاكًا)")):
            pa = menu.addAction(label)
            pa.setCheckable(True)
            pa.setChecked(bool(getattr(self.settings, name)))
            pa.triggered.connect(lambda checked, n=name: self.set_companion_option(n, checked))

        a = menu.addAction("دايمًا فوق النوافذ")
        a.setCheckable(True)
        a.setChecked(self.settings.always_on_top)
        a.triggered.connect(self.set_always_on_top)

        a = menu.addAction("Click-through (الماوس يعدّي من خلالها)")
        a.setCheckable(True)
        a.setChecked(self.settings.click_through)
        a.triggered.connect(self.set_click_through)

        size_menu = menu.addMenu("الحجم")
        for name, val in (("صغير جدًا", 120), ("صغير", 160), ("متوسط", 240), ("كبير", 340)):
            sa = size_menu.addAction(name)
            sa.triggered.connect(lambda checked=False, v=val: self.set_character_size(v))

        test_menu = menu.addMenu("تجربة الحالات")
        for st in NovaState:
            ta = test_menu.addAction(f"{st.value}  ({STATE_LABELS_AR[st]})")
            ta.triggered.connect(lambda checked=False, s=st: self.set_state(s))
        da = test_menu.addAction("تشغيل تلقائي لكل الحالات")
        da.setCheckable(True)
        da.setChecked(self._demo_timer.isActive())
        da.triggered.connect(self.set_demo)

        menu.addSeparator()
        ex = menu.addAction("خروج")
        ex.triggered.connect(self.quit_app)

        menu.exec(e.globalPos())
