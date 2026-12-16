"""صلاحيات، تحقق مسبق (لا تنفيذ جزئي)، بوابات التأكيد، الأوامر الخطيرة، ومنع Shell من اللغة الطبيعية."""
import unittest

from app.ai.plan import Plan, Step
from tests.helpers.fakes import FakeBackend, make_core


class Permissions(unittest.TestCase):
    def test_commands_disabled_means_nothing_handled(self):
        core, be, _ = make_core(enabled=False)
        r = core.handle_text("open notepad")
        self.assertFalse(r.handled)
        self.assertEqual(be.calls, [])

    def test_denied_by_default_permissions(self):
        for text in ("type hello", "press ctrl+c", "click 10 10", "take a screenshot", "close notepad",
                     "switch window", "delete file C:\\x.txt"):
            # «حذف الملفات» لا تُفعَّل بالموافقة أبدًا حتى لو قيل نعم؛ الباقي لا ينفَّذ ما لم يوافق المستخدم على التفعيل
            core, be, _ = make_core(confirm=(lambda p, s: True) if text.startswith("delete") else (lambda p, s: False))
            r = core.handle_text(text)
            self.assertEqual(be.calls, [], text)
            self.assertFalse(r.success, text)

    def test_consent_is_scoped_to_the_exact_action_and_not_persisted(self):
        asked = []
        core, be, s = make_core(confirm=lambda p, st: asked.append(p) or True)
        s.save = lambda: None
        r = core.handle_text("open notepad then close notepad")
        self.assertTrue(r.success, r.text)
        self.assertEqual(be.names(), ["launch", "terminate"])
        self.assertFalse(s.permissions["close_apps"])
        self.assertIn("close_app", asked[0])
        self.assertIn("إغلاق البرامج", asked[0])
        self.assertEqual(sum("close_app" in a for a in asked), 1)

    def test_declining_consent_keeps_permission_off_and_runs_nothing(self):
        core, be, s = make_core(confirm=lambda p, st: False)
        r = core.handle_text("open notepad then close notepad")
        self.assertFalse(r.success)
        self.assertEqual(be.calls, [])
        self.assertFalse(s.permissions["close_apps"])

    def test_no_prompt_without_a_confirm_callback(self):
        core, be, s = make_core()
        core.handle_text("close notepad")
        self.assertEqual(be.calls, [])
        self.assertFalse(s.permissions["close_apps"])

    def test_consent_never_enables_delete_files_or_mixed_with_other_problems(self):
        core, be, s = make_core(confirm=lambda p, st: True)
        core.handle_text("delete file C:\\x.txt")
        self.assertFalse(s.permissions["delete_files"])
        self.assertEqual(be.calls, [])

    def test_ai_planned_steps_can_never_trigger_a_permission_prompt(self):
        asked = []
        core, be, s = make_core(confirm=lambda p, st: asked.append(p) or True)
        plan = Plan(steps=[Step("close_app", {"name": "notepad"}, "x")], source="openai")
        out = core.executor.run(plan)
        self.assertEqual(asked, [])
        self.assertEqual(be.calls, [])
        self.assertFalse(s.permissions["close_apps"])

    def test_enabled_permission_allows(self):
        core, be, _ = make_core({"keyboard": True})
        core.handle_text("type Hello World")
        self.assertEqual(be.calls, [("type_text", ("Hello World",))])

    def test_feature_flags_gate_screen_and_game(self):
        core, be, s = make_core({"screenshots": True, "mouse": True})
        r = core.handle_text("what's on the screen")
        self.assertFalse(r.success)
        core, be, s = make_core({"keyboard": True})
        r = core.handle_text("game demo jump")
        self.assertEqual(be.calls, [])


class NoPartialExecution(unittest.TestCase):
    def test_late_denied_step_blocks_everything(self):
        core, be, _ = make_core()                                  # keyboard off
        r = core.handle_text("open notepad then type hi")
        self.assertEqual(be.calls, [])                             # حتى launch لم يُنفَّذ
        self.assertFalse(r.executed)
        self.assertTrue("Nothing was executed" in r.text or "لم أنفّذ شيئًا" in r.text, r.text)

    def test_late_unknown_tool_or_bad_args_block_everything(self):
        core, be, _ = make_core({"mouse": True})
        plan = Plan([Step("open_app", {"name": "notepad"}), Step("mouse_click", {"x": 99999, "y": 5})])
        res = core.executor.run(plan)
        self.assertEqual(be.calls, [])
        self.assertFalse(res.started)
        plan = Plan([Step("open_app", {"name": "notepad"}), Step("no_such_tool", {})])
        core.executor.run(plan)
        self.assertEqual(be.calls, [])
        plan = Plan([Step("open_app", {"name": "notepad"}), Step("open_website", {"url": "javascript:alert(1)"})])
        core.executor.run(plan)
        self.assertEqual(be.calls, [])

    def test_missing_arguments_detected_before_running(self):
        core, be, _ = make_core()
        res = core.executor.run(Plan([Step("open_app", {"name": "notepad"}), Step("search_web", {})]))
        self.assertEqual(be.calls, [])
        self.assertFalse(res.started)

    def test_unknown_extra_arguments_rejected(self):
        core, be, _ = make_core()
        core.executor.run(Plan([Step("open_app", {"name": "notepad", "evil": "x"})]))
        self.assertEqual(be.calls, [])

    def test_missing_dependency_reported_before_running(self):
        be = FakeBackend()
        be.missing_modules = {"pyautogui"}
        core, be, _ = make_core({"keyboard": True}, backend=be)
        r = core.handle_text("open notepad then type hello")
        self.assertEqual(be.calls, [])
        self.assertIn("pip install pyautogui", r.text)

    def test_runtime_failure_halts_remaining_steps(self):
        be = FakeBackend()
        be.fail_launch = True
        core, be, _ = make_core(backend=be)
        r = core.handle_text("open notepad then search for cats")
        self.assertEqual(be.names(), ["launch"])
        self.assertFalse(r.success)

    def test_plan_too_long_rejected(self):
        core, be, _ = make_core()
        res = core.executor.run(Plan([Step("wait", {"seconds": 0})] * 40))
        self.assertFalse(res.started)


class ConfirmationGates(unittest.TestCase):
    def test_declined_confirmation_cancels_whole_plan_before_anything_runs(self):
        asked = []
        core, be, _ = make_core({"close_apps": True}, confirm=lambda p, s: asked.append(p) or False)
        r = core.handle_text("open calculator then close notepad")
        self.assertEqual(len(asked), 1)
        self.assertEqual(be.calls, [])                  # حتى «افتح الحاسبة» لم تُنفَّذ
        self.assertFalse(r.success)

    def test_confirmed_runs_everything(self):
        core, be, _ = make_core({"close_apps": True}, confirm=lambda p, s: True)
        r = core.handle_text("open calculator then close notepad")
        self.assertEqual(be.names(), ["launch", "terminate"])
        self.assertTrue(r.success)

    def test_no_confirm_handler_denies(self):
        core, be, _ = make_core({"close_apps": True})
        core.handle_text("close notepad")
        self.assertEqual(be.calls, [])

    def test_confirm_callback_crash_denies(self):
        def boom(p, s):
            raise RuntimeError("dialog failed")
        core, be, _ = make_core({"close_apps": True}, confirm=boom)
        core.handle_text("close notepad")
        self.assertEqual(be.calls, [])

    def test_delete_goes_to_trash_after_confirm(self):
        core, be, _ = make_core({"delete_files": True}, confirm=lambda p, s: True)
        core.handle_text(r"delete file C:\Users\me\old.txt")
        self.assertEqual(be.names(), ["trash_path"])

    def test_stop_during_confirmation_denies(self):
        core, be, _ = make_core({"close_apps": True})

        def confirm(prompt, step):
            core.emergency_stop("button")
            return True                                 # حتى لو «وافق» بعد STOP لا ننفّذ
        core.set_confirm(confirm)
        core.handle_text("close notepad")
        self.assertEqual(be.calls, [])

    def test_shell_looking_text_is_blocked_before_confirmation(self):
        asked = []
        core, be, _ = make_core({"keyboard": True}, confirm=lambda p, s: asked.append(1) or False)
        core.handle_text("type powershell Get-Process")
        self.assertEqual(asked, [])
        self.assertEqual(be.calls, [])

    def test_terminal_window_requires_runtime_confirmation(self):
        be = FakeBackend()
        be.active_title = "Windows PowerShell"
        asked = []
        core, be, _ = make_core({"keyboard": True}, backend=be, confirm=lambda p, s: asked.append(p) or False)
        r = core.handle_text("type hello")
        self.assertTrue(asked)
        self.assertEqual(be.calls, [])
        core.handle_text("press enter")
        self.assertEqual(be.calls, [])
        core2, be2, _ = make_core({"keyboard": True}, backend=FakeBackend(), confirm=lambda p, s: asked.append(p) or False)
        core2.handle_text("type hello")                 # نافذة عادية (Notepad): بدون تأكيد
        self.assertEqual(be2.names(), ["type_text"])


class DangerousAndNoShell(unittest.TestCase):
    BAD = ["format C:", "del /s /q C:\\x", "rm -rf /", "reg delete HKLM\\x", "shutdown /s", "powershell -enc AAA",
           "python -c \"import os\"", "cmd /c dir", "mshta http://x", "taskkill /f /im explorer.exe"]

    def test_programmatic_dangerous_commands_blocked_even_when_confirmed(self):
        core, be, _ = make_core({"system_commands": True}, confirm=lambda p, s: True)
        for bad in self.BAD:
            core.executor.run(Plan([Step("run_command", {"command": bad})], source="api"))
        self.assertEqual(be.calls, [])

    def test_run_command_unreachable_from_natural_language_sources(self):
        core, be, _ = make_core({"system_commands": True}, confirm=lambda p, s: True)
        for src in ("rules", "llm"):
            core.executor.run(Plan([Step("run_command", {"command": "echo hi"})], source=src))
        self.assertEqual(be.calls, [])
        core.executor.run(Plan([Step("run_command", {"command": "echo hi"})], source="api"))
        self.assertEqual(be.names(), ["run_command"])

    def test_non_allowlisted_programmatic_command_is_blocked(self):
        core, be, _ = make_core({"system_commands": True}, confirm=lambda p, s: True)
        for command in ("whoami", "dir", "curl https://example.com", "echo hi && whoami"):
            core.executor.run(Plan([Step("run_command", {"command": command})], source="api"))
        self.assertEqual(be.calls, [])

    def test_safe_mode_blocks_side_effecting_tools(self):
        core, be, settings = make_core(safe_mode=True)
        core.executor.run(Plan([Step("open_app", {"name": "notepad"})]))
        self.assertEqual(be.calls, [])
        self.assertTrue(any(e.kind == "audit" for e in core.activity.entries()))

    def test_safe_mode_allows_explicitly_read_only_tool(self):
        core, be, _ = make_core({"windows": True}, safe_mode=True)
        core.executor.run(Plan([Step("list_windows", {})]))
        self.assertEqual(be.names(), ["list_windows"])

    def test_system_paths_cannot_be_deleted(self):
        core, be, _ = make_core({"delete_files": True}, confirm=lambda p, s: True)
        for path in ("C:\\Windows\\System32", "C:\\", "C:\\Program Files\\App", "/etc", "/etc/passwd",
                     "C:\\Users\\me\\..\\..\\Windows\\System32", "C:/Windows/../Windows/System32",
                     "..", "relative.txt", "~", "downloads", "التنزيلات", ""):
            core.executor.run(Plan([Step("delete_path", {"path": path})]))
        self.assertEqual(be.calls, [])

    def test_lookalike_folder_name_is_not_falsely_blocked(self):
        core, be, _ = make_core({"delete_files": True}, confirm=lambda p, s: True)
        core.executor.run(Plan([Step("delete_path", {"path": "C:\\Windowsold\\a.txt"})]))
        self.assertEqual(be.names(), ["trash_path"])

    def test_protected_processes_never_closed(self):
        core, be, _ = make_core({"close_apps": True}, confirm=lambda p, s: True)
        core.handle_text("close explorer")
        self.assertNotIn("terminate", be.names())

    def test_risky_hotkeys_need_confirmation(self):
        asked = []
        core, be, _ = make_core({"keyboard": True}, confirm=lambda p, s: asked.append(1) or False)
        core.handle_text("press alt+f4")
        self.assertTrue(asked)
        self.assertEqual(be.calls, [])

    def test_url_schemes(self):
        core, be, _ = make_core()
        for bad in ("javascript:alert(1)", "file:///C:/Windows/win.ini", "data:text/html,x", "vbscript:x"):
            core.executor.run(Plan([Step("open_website", {"url": bad})]))
        self.assertEqual(be.calls, [])
        core.handle_text("open github.com")
        self.assertEqual(be.calls, [("open_url", ("https://github.com",))])

    def test_unknown_apps_are_not_launched(self):
        core, be, _ = make_core()
        for t in ("open unknownappxyz", "open cmd", "open powershell"):
            core.handle_text(t)
        self.assertEqual(be.calls, [])


class SessionBehaviour(unittest.TestCase):
    def test_clarification_flow_end_to_end(self):
        core, be, _ = make_core()
        r = core.handle_text("open chrom")
        self.assertTrue(r.needs_answer)
        self.assertEqual(be.calls, [])
        r = core.handle_text("yes")
        self.assertEqual(be.names(), ["launch"])
        self.assertTrue(r.success)

    def test_clarification_cancelled(self):
        core, be, _ = make_core()
        core.handle_text("open chrom")
        core.handle_text("no")
        self.assertEqual(be.calls, [])

    def test_stop_clears_pending_question(self):
        core, be, _ = make_core()
        core.handle_text("open chrom")
        core.handle_text("stop")
        core.handle_text("yes")                          # لا شيء معلّق الآن: «yes» وحدها غير مفهومة
        self.assertEqual(be.calls, [])

    def test_pronoun_and_repeat(self):
        core, be, _ = make_core({"close_apps": True}, confirm=lambda p, s: True)
        core.handle_text("open notepad")
        core.handle_text("close it")
        self.assertEqual(be.calls[-1], ("terminate", ("notepad",)))
        be.calls.clear()
        core.handle_text("repeat")
        self.assertEqual(be.names()[:1], ["terminate"])


if __name__ == "__main__":
    unittest.main()
