"""عدة أوامر في جملة واحدة + فتح الألعاب/البرامج المثبّتة (Start/Steam/Epic). مجلدات وهمية؛ لا يُفتح شيء حقيقي."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.ai.commands import CommandParser
from app.computer import installed as I
from app.memory.session import SessionMemory
from tests.helpers.fakes import make_core


def tools(plan):
    return [s.tool for s in plan.steps]


class MultiCommand(unittest.TestCase):
    def setUp(self):
        self.p = CommandParser(SessionMemory())
        patcher = mock.patch.object(I, "entries", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self, text):
        plan = self.p.parse(text)
        self.assertTrue(plan.steps, plan.error or plan.question)
        return [(s.tool, s.args.get("name") or s.args.get("query")) for s in plan.steps]

    def test_conjunction_before_a_verb_splits(self):
        self.assertEqual(tools(self.p.parse("افتح كروم وافتح الحاسبة")), ["open_app", "open_app"])
        self.assertEqual(tools(self.p.parse("open chrome and open notepad")), ["open_app", "open_app"])
        self.assertEqual(tools(self.p.parse("افتح كروم، افتح المفكرة")), ["open_app", "open_app"])
        self.assertEqual(tools(self.p.parse("افتح كروم وابحث عن الطقس")), ["open_app", "search_web"])
        self.assertEqual(tools(self.p.parse("افتح كروم و افتح المفكرة و ابحث عن الطقس")),
                         ["open_app", "open_app", "search_web"])

    def test_lists_of_targets_and_verb_inheritance(self):
        self.assertEqual(tools(self.p.parse("افتح كروم والحاسبة")), ["open_app", "open_app"])
        self.assertEqual(tools(self.p.parse("open chrome, notepad and calculator")), ["open_app"] * 3)
        self.assertEqual(tools(self.p.parse("افتح كروم وبعدين الحاسبة")), ["open_app", "open_app"])

    def test_and_inside_search_or_typing_text_is_not_split(self):
        self.assertEqual(self.names("search for salt and pepper"), [("search_web", "salt and pepper")])
        self.assertEqual(tools(self.p.parse("ابحث عن القطط والكلاب")), ["search_web"])
        plan = self.p.parse("type hello and press enter")
        self.assertEqual(tools(plan), ["type_text", "press_keys"])
        self.assertEqual(plan.steps[0].args["text"], "hello")

    def test_unknown_item_in_a_list_does_not_guess(self):
        plan = self.p.parse("افتح كروم وبرنامجغريبجدا")
        self.assertFalse(plan.steps)                       # لا نفتح نصف الطلب بتخمين


class FakeLibrary(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="مكتبة ألعاب "))
        self.start = base / "Start Menu" / "Programs"
        (self.start / "Riot Games").mkdir(parents=True)
        (self.start / "Riot Games" / "VALORANT.lnk").write_bytes(b"lnk")
        (self.start / "Steam").mkdir()
        (self.start / "Steam" / "Steam.lnk").write_bytes(b"lnk")
        (self.start / "Steam" / "Uninstall Steam.lnk").write_bytes(b"lnk")
        (self.start / "Notes - Shortcut.lnk").write_bytes(b"lnk")
        steam = base / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        lib2 = base / "Games Library"
        (lib2 / "steamapps").mkdir(parents=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n "1"\n {\n  "path"\t\t"%s"\n }\n}\n' % str(lib2).replace("\\", "\\\\"), encoding="utf-8")
        (steam / "steamapps" / "appmanifest_730.acf").write_text('"AppState"\n{\n "appid"\t"730"\n "name"\t"Counter-Strike 2"\n}', encoding="utf-8")
        (lib2 / "steamapps" / "appmanifest_1.acf").write_text('"AppState"\n{\n "appid"\t"1"\n "name"\t"Steamworks Common Redistributables"\n}', encoding="utf-8")
        (lib2 / "steamapps" / "appmanifest_252490.acf").write_text('"AppState"\n{\n "appid"\t"252490"\n "name"\t"Rust"\n}', encoding="utf-8")
        epic = base / "Epic"
        epic.mkdir()
        (epic / "a.item").write_text(json.dumps({"DisplayName": "Fortnite", "CatalogNamespace": "fn", "CatalogItemId": "abc123",
                                                 "AppName": "Fortnite"}), encoding="utf-8")
        (epic / "bad.item").write_text("{not json", encoding="utf-8")
        self.roots, self.steam, self.epic = [self.start], [steam], epic

    def scan(self):
        return I.scan(self.roots, self.steam, self.epic)

    def test_scan_finds_shortcuts_steam_across_libraries_and_epic(self):
        names = {e.name: e for e in self.scan()}
        self.assertEqual(set(names), {"VALORANT", "Steam", "Notes", "Counter-Strike 2", "Rust", "Fortnite"})
        self.assertEqual(names["Counter-Strike 2"].target, "steam://rungameid/730")
        self.assertEqual(names["Rust"].target, "steam://rungameid/252490")        # مكتبة ثانية من libraryfolders.vdf
        self.assertTrue(names["Fortnite"].target.startswith("com.epicgames.launcher://apps/fn%3Aabc123%3AFortnite"))
        self.assertNotIn("Uninstall Steam", names)
        self.assertNotIn("Steamworks Common Redistributables", names)

    def test_scan_never_raises_on_missing_dirs(self):
        self.assertEqual(I.scan([Path("/no/such")], [Path("/no/such")], Path("/no/such")), [])

    def test_arabic_names_match_english_titles(self):
        es = self.scan()
        for q, want in [("فالورانت", "VALORANT"), ("ستيم", "Steam"), ("فورتنايت", "Fortnite"),
                        ("كاونتر سترايك", "Counter-Strike 2"), ("راست", "Rust"), ("valorant", "VALORANT")]:
            e, sure = I.match(q, es)
            self.assertEqual(e and e.name, want, q)
            self.assertTrue(sure, q)

    def test_unknown_and_ambiguous_are_not_confident(self):
        es = self.scan() + [I.Entry("Minecraft Launcher", "x.lnk", "shortcut"), I.Entry("Minecraft Dungeons", "y.lnk", "shortcut")]
        self.assertEqual(I.match("xyzqwerty", es), (None, False))
        e, sure = I.match("minecraft", es)
        self.assertFalse(sure)                               # اثنان متنافسان ⇒ نسأل المستخدم

    def test_allowlist_blocks_arbitrary_targets(self):
        ok = I.is_allowed_target
        self.assertTrue(ok("steam://rungameid/730"))
        self.assertTrue(ok("com.epicgames.launcher://apps/fn%3Aabc%3AFortnite?action=launch&silent=true"))
        self.assertTrue(ok(str(self.start / "Steam" / "Steam.lnk"), roots=[self.start]))
        for bad in ("steam://run/730 -applaunch evil", "steam://rungameid/730; calc", r"C:\Windows\System32\cmd.exe",
                    "https://evil.example", "powershell -c x", "steam://rungameid/abc", str(self.start / "x.exe")):
            self.assertFalse(ok(bad, roots=[self.start]), bad)
        outside = Path(tempfile.mkdtemp()) / "evil.lnk"
        outside.write_bytes(b"x")
        self.assertFalse(ok(str(outside), roots=[self.start]))

    def test_parser_plans_open_installed_and_asks_when_unsure(self):
        es = self.scan() + [I.Entry("Minecraft Launcher", "x.lnk", "shortcut")]
        with mock.patch.object(I, "entries", return_value=es):
            p = CommandParser(SessionMemory())
            self.assertEqual([(s.tool, s.args["name"]) for s in p.parse("شغل فالورانت").steps], [("open_installed", "VALORANT")])
            self.assertEqual(tools(p.parse("افتح لعبة فورتنايت")), ["open_installed"])
            self.assertEqual(tools(p.parse("افتح فالورانت وبعدين راست")), ["open_installed", "open_installed"])
            unsure = p.parse("افتح ماين")
            self.assertTrue(unsure.question or unsure.error)

    def test_end_to_end_launches_only_allowlisted_target(self):
        es = self.scan()
        with mock.patch.object(I, "entries", return_value=es), \
                mock.patch.object(I, "default_roots", return_value=[self.start]):
            core, be, _ = make_core()
            r = core.handle_text("افتح فالورانت")
            self.assertTrue(r.success, r.text)
            self.assertIn("launch_target", be.names())
            self.assertTrue(I.is_allowed_target(be.calls[-1][1][0], roots=[self.start]))
            self.assertIn("أرسلت أمر", r.text)                  # لا ندّعي أن اللعبة ظهرت فعلًا

    def test_tool_refuses_unknown_name_and_respects_permission(self):
        with mock.patch.object(I, "entries", return_value=self.scan()):
            core, be, _ = make_core(perms={"open_apps": False})
            r = core.handle_text("افتح فالورانت")
            self.assertFalse(r.success)
            self.assertNotIn("launch_target", be.names())


if __name__ == "__main__":
    unittest.main()
