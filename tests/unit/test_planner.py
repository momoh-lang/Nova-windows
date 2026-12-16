"""فهم الأوامر (عربي/إنجليزي): خطوات متعددة، سياق، توضيح عند الغموض، ولا Shell من اللغة الطبيعية."""
import unittest

from app.ai.commands import CommandParser, split_clauses
from app.computer.catalog import resolve_app
from app.memory.session import SessionMemory


def tools(plan):
    return [s.tool for s in plan.steps]


class SingleCommands(unittest.TestCase):
    def setUp(self):
        self.p = CommandParser(SessionMemory())

    def test_open_app_en_ar(self):
        for text, app in [("open notepad", "notepad"), ("Open Calculator", "calculator"),
                          ("افتح الحاسبة", "calculator"), ("شغل المفكرة", "notepad"), ("please launch chrome", "chrome")]:
            plan = self.p.parse(text)
            self.assertEqual(tools(plan), ["open_app"], text)
            self.assertEqual(resolve_app(plan.steps[0].args["name"]), app, text)

    def test_websites_and_search(self):
        self.assertEqual(tools(self.p.parse("open youtube.com")), ["open_website"])
        self.assertEqual(tools(self.p.parse("افتح يوتيوب")), ["open_website"])
        plan = self.p.parse("search youtube for lofi music")
        self.assertEqual((plan.steps[0].tool, plan.steps[0].args["engine"]), ("search_web", "youtube"))
        self.assertEqual(tools(self.p.parse("ابحث عن الطقس")), ["search_web"])

    def test_folders_and_paths(self):
        self.assertEqual(tools(self.p.parse("open downloads folder")), ["open_path"])
        self.assertEqual(tools(self.p.parse("افتح مجلد التنزيلات")), ["open_path"])
        plan = self.p.parse(r"open C:\Users\Me\My Docs\Notes.txt")
        self.assertEqual(plan.steps[0].args["path"], r"C:\Users\Me\My Docs\Notes.txt")   # حالة الأحرف محفوظة

    def test_typing_preserves_case_and_arabic(self):
        self.assertEqual(self.p.parse("Type Hello World").steps[0].args["text"], "Hello World")
        self.assertEqual(self.p.parse("اكتب مرحبا بك").steps[0].args["text"], "مرحبا بك")

    def test_keys_mouse_screen(self):
        self.assertEqual(self.p.parse("press ctrl+c").steps[0].args["keys"], ["ctrl", "c"])
        click = self.p.parse("double click 100 200").steps[0]
        self.assertEqual((click.tool, click.args["clicks"], click.args["x"]), ("mouse_click", 2, 100))
        self.assertEqual(tools(self.p.parse("scroll down")), ["mouse_scroll"])
        self.assertEqual(tools(self.p.parse("take a screenshot")), ["take_screenshot"])
        self.assertEqual(tools(self.p.parse("خد سكرين شوت")), ["take_screenshot"])
        self.assertEqual(tools(self.p.parse("switch to chrome")), ["switch_window"])
        self.assertEqual(tools(self.p.parse("what's on the screen")), ["inspect_screen"])

    def test_chitchat_has_reply_not_steps(self):
        for t in ("hello", "مرحبا", "what time is it", "who are you"):
            plan = self.p.parse(t)
            self.assertTrue(plan.reply and not plan.steps, t)

    def test_unknown_text_is_an_error_not_a_guess(self):
        plan = self.p.parse("blah blah blah")
        self.assertTrue(plan.error and not plan.steps)
        self.assertTrue(self.p.parse("open nonexistentappxyz").error)


class MultiStep(unittest.TestCase):
    def setUp(self):
        self.p = CommandParser(SessionMemory())

    def test_split_markers(self):
        self.assertEqual(len(split_clauses("open notepad then type hi and then press enter")), 3)
        self.assertEqual(len(split_clauses("افتح كروم ثم ابحث عن الطقس وبعدين صور الشاشة")), 3)

    def test_arabic_and_english_chains(self):
        self.assertEqual(tools(self.p.parse("افتح الحاسبة ثم ابحث عن الطقس")), ["open_app", "search_web"])
        self.assertEqual(tools(self.p.parse("open notepad then type Hello then press ctrl+s")),
                         ["open_app", "type_text", "press_keys"])

    def test_pronoun_refers_to_app_opened_earlier_in_same_plan(self):
        plan = self.p.parse("open notepad then close it")
        self.assertEqual(tools(plan), ["open_app", "close_app"])
        self.assertEqual(plan.steps[1].args["name"], "notepad")

    def test_unparseable_part_rejects_the_whole_plan(self):
        plan = self.p.parse("open notepad then do a backflip")
        self.assertTrue(plan.error)
        self.assertEqual(plan.steps, [])

    def test_session_context_across_turns(self):
        s = SessionMemory(last_app="calculator")
        plan = CommandParser(s).parse("close it")
        self.assertEqual(plan.steps[0].args["name"], "calculator")


class Clarification(unittest.TestCase):
    def setUp(self):
        self.p = CommandParser(SessionMemory())

    def test_bare_verbs_ask_instead_of_guessing(self):
        for text, answer, expected in [("open", "calculator", "open_app"), ("افتح", "نوتباد", "open_app"),
                                       ("search", "cats", "search_web"), ("type", "hello", "type_text")]:
            plan = self.p.parse(text)
            self.assertTrue(plan.needs_clarification and not plan.steps, text)
            self.assertEqual(tools(plan.on_answer(answer)), [expected], text)

    def test_typo_asks_for_confirmation(self):
        plan = self.p.parse("open chrom")
        self.assertTrue(plan.needs_clarification)
        self.assertIn("chrome", plan.question)
        self.assertEqual(tools(plan.on_answer("yes")), ["open_app"])
        self.assertTrue(plan.on_answer("no").reply)
        self.assertEqual(plan.on_answer("no").steps, [])

    def test_close_it_without_context_asks(self):
        plan = self.p.parse("close it")
        self.assertTrue(plan.needs_clarification)
        self.assertEqual(tools(plan.on_answer("notepad")), ["close_app"])

    def test_delete_pronoun_never_guesses_a_target(self):
        for t in ("delete it", "احذفها", "امسحها"):
            plan = self.p.parse(t)
            self.assertTrue(plan.needs_clarification and not plan.steps, t)

    def test_answer_in_the_middle_of_a_chain_resumes_the_rest(self):
        plan = self.p.parse("open chrom then search for cats")
        self.assertTrue(plan.needs_clarification)
        done = plan.on_answer("yes")
        self.assertEqual(tools(done), ["open_app", "search_web"])

    def test_question_language_follows_user(self):
        self.assertIn("What", self.p.parse("open").question)
        self.assertIn("ماذا", self.p.parse("افتح").question)


class NoShellFromNaturalLanguage(unittest.TestCase):
    def test_parser_never_produces_shell_tools(self):
        p = CommandParser(SessionMemory())
        for text in ("run powershell Get-Process", "execute rm -rf /", "run python -c print(1)", "cmd /c dir",
                     "شغل أمر del /s", "run command format c:", "open cmd", "open powershell", "open terminal"):
            plan = p.parse(text)
            self.assertNotIn("run_command", tools(plan), text)
            self.assertNotIn("open_app", [s.tool for s in plan.steps if s.args.get("name", "").lower()
                                           in ("cmd", "powershell", "terminal", "python")], text)


if __name__ == "__main__":
    unittest.main()


class EgyptianDialect(unittest.TestCase):
    """عبارات عامية مصرية شائعة (انحدار: كان الفاعل يلتصق بالفعل مثل «افتحلي» فلا يُفهم)."""

    def setUp(self):
        self.p = CommandParser(SessionMemory())

    def test_open_with_li_suffix_and_dialect_openers(self):
        for text, app in [("افتحلي كروم", "chrome"), ("نوفا شغللي الحاسبة", "calculator"), ("ممكن تفتحلي المفكرة", "notepad"),
                          ("عايزك تفتح كروم", "chrome"), ("يلا افتح الحاسبة", "calculator"),
                          ("معلش افتحلي كروم", "chrome"), ("يا نوفا فتحلي المفكرة", "notepad")]:
            plan = self.p.parse(text)
            self.assertEqual(tools(plan), ["open_app"], text)
            self.assertEqual(resolve_app(plan.steps[0].args["name"]), app, text)

    def test_search_close_variants(self):
        self.assertEqual(tools(self.p.parse("دورلي على سعر الدولار")), ["search_web"])
        self.assertEqual(tools(self.p.parse("ابحثلي عن الطقس")), ["search_web"])
        self.assertEqual(tools(self.p.parse("افتحلي كروم وبعدين دورلي على الطقس")), ["open_app", "search_web"])
        self.assertEqual(tools(self.p.parse("قفللي المفكرة"))[:1], ["close_app"])
        self.assertEqual(tools(self.p.parse("سكرلي الحاسبة"))[:1], ["close_app"])
