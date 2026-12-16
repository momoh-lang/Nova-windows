"""أدوات اختبار مشتركة: Backend وهمي يسجّل ما «كان سيفعله» دون لمس الجهاز."""
from __future__ import annotations

import time

from app.computer.backend import BackendError
from app.config.settings import Settings
from app.core.activity_log import ActivityLog
from app.core.assistant import AssistantCore


class FakeBackend:
    READ_ONLY = {"module_available": True, "path_exists": True, "active_window_title": "Notepad",
                 "screen_size": (1920, 1080), "list_processes": ["explorer.exe", "python"]}

    def __init__(self):
        self.calls = []
        self.fail_launch = False
        self.missing_modules = set()
        self.active_title = "Notepad"
        self.on_call = {}               # name -> callable يُنفَّذ عند الاستدعاء (لمحاكاة STOP أثناء الخطوة)
        self.delay = {}                 # name -> ثوانٍ

    def module_available(self, name):
        return name not in self.missing_modules

    def path_exists(self, path):
        return True

    def active_window_title(self):
        return self.active_title

    def screen_size(self):
        return (1920, 1080)

    def list_processes(self):
        return ["explorer.exe", "python"]

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def rec(*a, **k):
            self.calls.append((name, a))
            if name in self.delay:
                time.sleep(self.delay[name])
            if name in self.on_call:
                self.on_call[name]()
            if name == "terminate":
                return True
            if name == "launch" and self.fail_launch:
                raise BackendError("no such app")
            return None
        return rec

    def names(self):
        return [c[0] for c in self.calls]


def make_core(perms=None, enabled=True, confirm=None, backend=None, **settings_kw):
    s = Settings(commands_enabled=enabled, **settings_kw)
    if perms:
        s.permissions.update(perms)
    be = backend or FakeBackend()
    core = AssistantCore(s, backend=be, confirm=confirm, activity=ActivityLog(to_file=False))
    return core, be, s
