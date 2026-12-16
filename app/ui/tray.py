from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QRadialGradient, QBrush
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.utils.logger import get_logger

log = get_logger("nova.tray")


def _make_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    g = QRadialGradient(QPointF(24, 22), 40)
    g.setColorAt(0.0, QColor("#7CF3FF"))
    g.setColorAt(1.0, QColor("#0077A8"))
    p.setBrush(QBrush(g))
    p.setPen(Qt.NoPen)
    p.drawEllipse(6, 6, 52, 52)
    p.end()
    return QIcon(pix)


class NovaTray(QSystemTrayIcon):
    def __init__(self, app, window):
        super().__init__(_make_icon(), app)
        self.window = window
        self.setToolTip("NOVA")

        self.menu = QMenu()
        self.act_toggle = QAction("إظهار / إخفاء NOVA", self.menu)
        self.act_toggle.triggered.connect(self.window.toggle_visibility)

        self.act_listen = QAction("ابدأ الاستماع 🎤", self.menu)
        self.act_listen.triggered.connect(self.window.toggle_listening)

        self.act_wake = QAction("Enable Wake Word", self.menu)
        self.act_wake.triggered.connect(
            lambda: self.window.set_wake_word_enabled(not self.window.settings.wake_word_enabled)
        )

        self.act_privacy = QAction("Privacy Mode 🔒", self.menu)
        self.act_privacy.setCheckable(True)
        self.act_privacy.triggered.connect(self.window.set_privacy_mode)

        self.act_settings = QAction("Open Settings", self.menu)
        self.act_settings.triggered.connect(self.window.open_settings)

        self.act_top = QAction("دايمًا فوق النوافذ", self.menu)
        self.act_top.setCheckable(True)
        self.act_top.triggered.connect(self.window.set_always_on_top)

        self.act_ct = QAction("Click-through", self.menu)
        self.act_ct.setCheckable(True)
        self.act_ct.triggered.connect(self.window.set_click_through)

        self.act_stop = QAction("⏹ STOP — إيقاف طارئ", self.menu)
        self.act_stop.triggered.connect(self.window.emergency_stop)

        self.act_activity = QAction("Activity Log…", self.menu)
        self.act_activity.triggered.connect(self.window.open_activity_log)

        self.act_exit = QAction("Quit — خروج", self.menu)
        self.act_exit.triggered.connect(self.window.quit_app)

        self.menu.addAction(self.act_stop)
        self.menu.addAction(self.act_toggle)
        self.menu.addAction(self.act_listen)
        self.menu.addAction(self.act_activity)
        self.menu.addAction(self.act_wake)
        self.menu.addAction(self.act_privacy)
        self.menu.addAction(self.act_settings)
        self.menu.addAction(self.act_top)
        self.menu.addAction(self.act_ct)
        self.menu.addSeparator()
        self.menu.addAction(self.act_exit)
        self.menu.aboutToShow.connect(self._sync)
        self.window.audio.status_changed.connect(self._on_status)
        self.window.audio.privacy_changed.connect(lambda _v: self._sync())
        self.window.audio.wake_enabled_changed.connect(lambda _v: self._sync())

        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)
        self.show()

    def _on_status(self, text: str):
        self.setToolTip(f"NOVA — {text}")

    def _sync(self):
        st = self.window.settings
        self.act_wake.setText("Disable Wake Word" if st.wake_word_enabled else "Enable Wake Word")
        self.act_privacy.setChecked(st.privacy_mode)
        self.act_listen.setEnabled(not st.privacy_mode)
        self.act_listen.setText(
            "أوقف الاستماع" if self.window.voice.is_active() else "ابدأ الاستماع 🎤"
        )
        self.act_top.setChecked(self.window.settings.always_on_top)
        self.act_ct.setChecked(self.window.settings.click_through)

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.window.toggle_visibility()
