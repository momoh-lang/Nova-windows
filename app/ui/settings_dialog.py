"""نافذة Settings — قسم Audio (الميكروفون، كلمة التنبيه، Privacy، اللغات).

لا تلمس الصوت مباشرة: كل التغييرات الحيّة تمر عبر AudioManager.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.audio.audio_manager import AudioManager
from app.audio.microphone import MicTestResult, list_input_devices
from app.config.languages import (
    all_languages, get_language, installed_vosk_models, wake_capable_languages,
)
from app.config.settings import MAX_AUTO_LANGUAGES, Settings
from app.utils.logger import get_logger

log = get_logger("nova.settings_ui")

TIMEOUT_CHOICES = (3, 5, 7, 10)
SENSITIVITY_CHOICES = (("low", "Low — منخفضة (تنبيهات خاطئة أقل)"),
                       ("medium", "Medium — متوسطة"),
                       ("high", "High — عالية (يلتقط بسهولة أكبر)"))
MIN_PHRASE, MAX_PHRASE = 2, 40


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, audio: AudioManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.settings = settings
        self.audio = audio
        self._phrase_edits: dict[str, QLineEdit] = {}
        self._wake_checks: dict[str, QCheckBox] = {}
        self._auto_checks: dict[str, QCheckBox] = {}
        self._loading = False

        self.setWindowTitle("NOVA — Settings")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(460)
        self.resize(500, 640)

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        col = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        col.addWidget(self._build_general())
        col.addWidget(self._build_mic())
        col.addWidget(self._build_wake())
        col.addWidget(self._build_language())
        col.addStretch(1)

        buttons = QHBoxLayout()
        self.save_btn = QPushButton("حفظ")
        self.save_btn.clicked.connect(self._save)
        close_btn = QPushButton("إغلاق")
        close_btn.clicked.connect(self.close)
        buttons.addWidget(self.save_btn)
        buttons.addWidget(close_btn)
        outer.addLayout(buttons)

        self.audio.mic_test_level.connect(self._on_test_level)
        self.audio.mic_test_finished.connect(self._on_test_finished)
        self.audio.privacy_changed.connect(self._sync_toggles)
        self.audio.wake_enabled_changed.connect(self._sync_toggles)
        self.audio.language_detected.connect(self._on_language_detected)
        self.audio.devices_changed.connect(lambda _d: self._fill_devices())
        self._sync_toggles()

    # ------------------------------------------------------------ بناء الأقسام
    def _build_general(self) -> QGroupBox:
        box = QGroupBox("Audio — التحكم الأساسي")
        lay = QVBoxLayout(box)
        self.privacy_cb = QCheckBox("Privacy Mode 🔒 (يوقف الميكروفون وكلمة التنبيه تمامًا)")
        self.privacy_cb.toggled.connect(self._on_privacy)
        self.wake_cb = QCheckBox("Wake Word: ON (كلمة التنبيه)")
        self.wake_cb.toggled.connect(self._on_wake)
        self.start_cb = QCheckBox("Start Wake Word with NOVA (تشغيل كلمة التنبيه مع بدء NOVA)")
        self.start_cb.toggled.connect(self._on_start_with_nova)
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #5a6b7b;")
        self.audio.status_changed.connect(self.status_label.setText)
        lay.addWidget(self.privacy_cb)
        lay.addWidget(self.wake_cb)
        lay.addWidget(self.start_cb)
        lay.addWidget(self.status_label)
        return box

    def _build_mic(self) -> QGroupBox:
        box = QGroupBox("الميكروفون")
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        self.mic_combo = QComboBox()
        self.mic_combo.activated.connect(self._on_mic_chosen)
        refresh = QPushButton("تحديث")
        refresh.clicked.connect(self._fill_devices)
        row.addWidget(self.mic_combo, 1)
        row.addWidget(refresh)
        lay.addLayout(row)

        self.test_btn = QPushButton("Test Microphone 🎤 (3 ثواني)")
        self.test_btn.clicked.connect(self._on_test)
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setTextVisible(False)
        self.level_bar.setFixedHeight(12)
        self.test_label = QLabel("")
        self.test_label.setWordWrap(True)
        lay.addWidget(self.test_btn)
        lay.addWidget(self.level_bar)
        lay.addWidget(self.test_label)
        self._fill_devices()
        return box

    def _build_wake(self) -> QGroupBox:
        box = QGroupBox("كلمة التنبيه (Wake Word)")
        lay = QVBoxLayout(box)
        form = QFormLayout()
        self.sens_combo = QComboBox()
        for value, title in SENSITIVITY_CHOICES:
            self.sens_combo.addItem(title, value)
        self.timeout_combo = QComboBox()
        for sec in TIMEOUT_CHOICES:
            self.timeout_combo.addItem(f"{sec} ثواني", sec)
        form.addRow("الحساسية:", self.sens_combo)
        form.addRow("مهلة الأمر بعد التنبيه:", self.timeout_combo)
        lay.addLayout(form)

        hint = QLabel("فعّل اللغات وعدّل الكلمة لكل لغة. ✓ Offline = نموذج Vosk مثبت على جهازك.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #5a6b7b;")
        lay.addWidget(hint)

        installed = set(installed_vosk_models())
        for lang in wake_capable_languages(self.settings.wake_phrases):
            row = QHBoxLayout()
            cb = QCheckBox(lang.label + ("  ✓ Offline" if lang.code in installed else ""))
            cb.setMinimumWidth(190)
            edit = QLineEdit()
            edit.setMaxLength(MAX_PHRASE)
            edit.setPlaceholderText(lang.wake_phrase)
            edit.setLayoutDirection(Qt.RightToLeft if lang.script == "arabic" else Qt.LeftToRight)
            reset = QPushButton("افتراضي")
            reset.setFixedWidth(64)
            reset.clicked.connect(lambda checked=False, e=edit, d=lang.wake_phrase: e.setText(d))
            row.addWidget(cb)
            row.addWidget(edit, 1)
            row.addWidget(reset)
            lay.addLayout(row)
            self._wake_checks[lang.code] = cb
            self._phrase_edits[lang.code] = edit

        self.cloud_cb = QCheckBox("السماح بالتعرف السحابي (يرسل الجمل القصيرة إلى Google)")
        lay.addWidget(self.cloud_cb)
        return box

    def _build_language(self) -> QGroupBox:
        box = QGroupBox("لغة الكلام")
        lay = QVBoxLayout(box)
        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Auto Detect — اكتشاف تلقائي", "auto")
        self.mode_combo.addItem("Manual — يدوي", "manual")
        self.manual_combo = QComboBox()
        for lang in all_languages():
            self.manual_combo.addItem(lang.label, lang.code)
        form.addRow("الوضع:", self.mode_combo)
        form.addRow("اللغة (في الوضع اليدوي):", self.manual_combo)
        lay.addLayout(form)

        lay.addWidget(QLabel(f"لغات الاكتشاف التلقائي (حتى {MAX_AUTO_LANGUAGES}):"))
        grid = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        langs = all_languages()
        half = (len(langs) + 1) // 2
        for i, lang in enumerate(langs):
            cb = QCheckBox(lang.label)
            cb.toggled.connect(self._limit_auto)
            (left if i < half else right).addWidget(cb)
            self._auto_checks[lang.code] = cb
        grid.addLayout(left)
        grid.addLayout(right)
        lay.addLayout(grid)

        self.detected_label = QLabel(f"Detected Language: {self.audio.last_language_label()}")
        self.detected_label.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.detected_label)
        return box

    # ------------------------------------------------------------ مزامنة مع الإعدادات
    def showEvent(self, e) -> None:
        self._load_from_settings()
        self._fill_devices()
        super().showEvent(e)

    def _load_from_settings(self) -> None:
        s = self.settings
        self._loading = True
        try:
            self.sens_combo.setCurrentIndex(max(0, self.sens_combo.findData(s.wake_sensitivity)))
            self.timeout_combo.setCurrentIndex(
                max(0, self.timeout_combo.findData(int(round(s.command_timeout_seconds)))))
            for code, edit in self._phrase_edits.items():
                edit.setText(s.wake_phrases.get(code, ""))
                edit.setPlaceholderText(get_language(code).wake_phrase if get_language(code) else "")
            for code, cb in self._wake_checks.items():
                cb.setChecked(code in s.wake_languages)
            for code, cb in self._auto_checks.items():
                cb.setChecked(code in s.auto_languages)
            self.cloud_cb.setChecked(s.allow_cloud_wake_word)
            self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(s.language_mode)))
            self.manual_combo.setCurrentIndex(max(0, self.manual_combo.findData(s.stt_language)))
            self.detected_label.setText(f"Detected Language: {self.audio.last_language_label()}")
            self.status_label.setText(self.audio.status_text())
        finally:
            self._loading = False
        self._sync_toggles()

    def _sync_toggles(self, *_args) -> None:
        self._loading = True
        try:
            self.privacy_cb.setChecked(self.settings.privacy_mode)
            self.wake_cb.setChecked(self.settings.wake_word_enabled)
            self.start_cb.setChecked(self.settings.start_wake_with_nova)
            self.test_btn.setEnabled(not self.settings.privacy_mode)
            self.status_label.setText(self.audio.status_text())
        finally:
            self._loading = False

    # ------------------------------------------------------------ تغييرات حيّة
    def _on_privacy(self, value: bool) -> None:
        if not self._loading:
            self.audio.set_privacy(value)

    def _on_wake(self, value: bool) -> None:
        if not self._loading:
            self.audio.set_wake_enabled(value)

    def _on_start_with_nova(self, value: bool) -> None:
        if not self._loading:
            self.settings.start_wake_with_nova = bool(value)
            self.settings.save()

    def _fill_devices(self) -> None:
        current = self.settings.microphone_name
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem("الافتراضي (Windows)", None)
        try:
            devices = list_input_devices()
        except Exception:
            log.warning("Could not list microphones", exc_info=True)
            devices = []
        for dev in devices:
            self.mic_combo.addItem(dev.name + ("  (الافتراضي)" if dev.is_default else ""), dev.name)
        if not devices:
            self.mic_combo.addItem("Microphone: Not Available — لا يوجد ميكروفون", "__none__")
        idx = self.mic_combo.findData(current)
        self.mic_combo.setCurrentIndex(max(0, idx))
        self.mic_combo.blockSignals(False)

    def _on_mic_chosen(self, _index: int) -> None:
        name = self.mic_combo.currentData()
        if name == "__none__":
            return
        self.settings.microphone_name = name
        self.settings.save()
        log.info("Microphone changed")
        self.audio.request_wake_restart()

    def _on_test(self) -> None:
        if self.audio.test_microphone():
            self.test_btn.setEnabled(False)
            self.test_label.setText("تكلّم الآن بصوت عادي... 🎤")
            self.test_label.setStyleSheet("")
        else:
            self.test_label.setText("لا يمكن بدء الاختبار الآن (NOVA تستمع أو الاختبار يعمل).")

    def _on_test_level(self, level: float) -> None:
        self.level_bar.setValue(int(level * 100))

    def _on_test_finished(self, result: MicTestResult) -> None:
        self.level_bar.setValue(0)
        self.test_btn.setEnabled(not self.settings.privacy_mode)
        text = result.headline
        if result.device:
            text += f"\nالجهاز: {result.device}"
        if result.status in ("ok", "quiet"):
            text += f"\nأعلى مستوى: {result.peak}"
            if result.status == "quiet":
                text += "\nالصوت ضعيف جدًا: قرّب الميكروفون أو ارفع مستواه في Windows."
        elif result.detail:
            text += f"\n{result.detail}"
        self.test_label.setText(text)
        self.test_label.setStyleSheet("color: #1b7f3b;" if result.ok else "color: #b3261e;")

    def _on_language_detected(self, _code: str) -> None:
        self.detected_label.setText(f"Detected Language: {self.audio.last_language_label()}")

    def _limit_auto(self, _checked: bool) -> None:
        if self._loading:
            return
        chosen = [c for c, cb in self._auto_checks.items() if cb.isChecked()]
        if len(chosen) > MAX_AUTO_LANGUAGES:
            sender = self.sender()
            if isinstance(sender, QCheckBox):
                sender.setChecked(False)
            self.test_label.setText(f"الحد الأقصى {MAX_AUTO_LANGUAGES} لغات (كل لغة = طلب إنترنت).")

    # ------------------------------------------------------------ حفظ
    def _save(self) -> None:
        s = self.settings
        phrases: dict[str, str] = {}
        for code, edit in self._phrase_edits.items():
            text = " ".join(edit.text().split())
            if not text:
                continue                      # فارغ = الكلمة الافتراضية
            if len(text) < MIN_PHRASE:
                QMessageBox.warning(self, "كلمة التنبيه",
                                    f"الكلمة قصيرة جدًا (على الأقل {MIN_PHRASE} حروف): {code}")
                return
            default = get_language(code).wake_phrase if get_language(code) else ""
            if text.lower() != default.lower():
                phrases[code] = text
        wake_langs = [c for c, cb in self._wake_checks.items() if cb.isChecked()]
        if not wake_langs:
            QMessageBox.warning(self, "كلمة التنبيه", "اختر لغة واحدة على الأقل لكلمة التنبيه.")
            return
        auto_langs = [c for c, cb in self._auto_checks.items() if cb.isChecked()]
        if not auto_langs:
            QMessageBox.warning(self, "لغة الكلام", "اختر لغة واحدة على الأقل للاكتشاف التلقائي.")
            return

        wake_changed = (
            phrases != s.wake_phrases or wake_langs != s.wake_languages
            or self.sens_combo.currentData() != s.wake_sensitivity
            or self.cloud_cb.isChecked() != s.allow_cloud_wake_word
        )
        s.wake_phrases = phrases
        s.wake_languages = wake_langs
        s.wake_sensitivity = self.sens_combo.currentData()
        s.command_timeout_seconds = float(self.timeout_combo.currentData())
        s.allow_cloud_wake_word = self.cloud_cb.isChecked()
        s.language_mode = self.mode_combo.currentData()
        s.stt_language = self.manual_combo.currentData()
        s.auto_languages = auto_langs
        s.__post_init__()                     # يعيد التحقق من القيم
        s.save()
        log.info("Audio settings saved (wake changed=%s)", wake_changed)
        if wake_changed:
            self.audio.request_wake_restart()
        self._load_from_settings()
        self.test_label.setText("تم الحفظ ✓")
        self.test_label.setStyleSheet("color: #1b7f3b;")

    def closeEvent(self, e) -> None:
        self.audio.cancel_mic_test()
        super().closeEvent(e)
