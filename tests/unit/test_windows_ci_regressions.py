"""اختبارات انحدار لعلة CI على Windows (PR #1): عدّاء windows-latest فيه اختصارات حقيقية
مثل «Google Chrome» في قائمة Start، فتغيّر سلوك مطابقة «open chrom» بين Linux وWindows.
هذه الاختبارات تثبّت السلوك الصحيح على المنصتين: لا فتح تلقائي لتطابق جزئي،
وسؤال التوضيح دائمًا عن التهجئة المعروفة من catalog.py."""
import unittest
from unittest import mock

from app.computer import installed as I


def tools(plan):
    return [s.tool for s in plan.steps]


class WindowsStartMenuShortcuts(unittest.TestCase):
    """مكتبة تحاكي قائمة Start على عدّاء windows-latest / جهاز مستخدم حقيقي."""

    def setUp(self):
        self.runner = [I.Entry("Google Chrome", "C:/ProgramData/.../Google Chrome.lnk", "shortcut"),
                       I.Entry("Microsoft Edge", "C:/ProgramData/.../Microsoft Edge.lnk", "shortcut"),
                       I.Entry("Visual Studio Code", "C:/ProgramData/.../Code.lnk", "shortcut"),
                       I.Entry("Windows PowerShell", "C:/ProgramData/.../powershell.lnk", "shortcut"),
                       I.Entry("Git", "C:/ProgramData/.../Git.lnk", "shortcut"),
                       I.Entry("Notepad", "C:/ProgramData/.../Notepad.lnk", "shortcut")]

    def test_partial_typo_is_never_a_confident_auto_launch(self):
        for query in ("chrom", "googl", "edg", "visua"):
            entry, sure = I.match(query, self.runner)
            self.assertFalse(sure, f"{query!r} became a confident match: {entry and entry.name}")
            # المرشّح (إن وُجد) يجب أن يبقى سؤالًا للمستخدم وليس تنفيذًا صامتًا.

    def test_find_defers_to_catalog_spelling_for_known_app_typos(self):
        from app.computer.catalog import suggest_app
        self.assertEqual(suggest_app("chrom"), "chrome")
        with mock.patch.object(I, "entries", return_value=self.runner):
            entry, sure = I.find("chrom")
            # مع وجود اختصار «Google Chrome» حقيقي: نرجع None ليعرض المحلّل سؤال «chrome» الثابت
            self.assertIsNone(entry, "find() must defer to the catalog hint on real machines")
            self.assertFalse(sure)

    def test_parser_still_asks_the_chrome_question_end_to_end(self):
        from app.ai.commands import CommandParser
        from app.memory.session import SessionMemory
        with mock.patch.object(I, "entries", return_value=self.runner):
            plan = CommandParser(SessionMemory()).parse("open chrom")
        self.assertTrue(plan.needs_clarification)
        self.assertIn("chrome", plan.question)             # السؤال عن التهجئة المعروفة
        self.assertEqual(tools(plan.on_answer("yes")), ["open_app"])
        self.assertTrue(plan.on_answer("no").reply and not plan.on_answer("no").steps)

    def test_confident_exact_names_still_open_installed(self):
        with mock.patch.object(I, "entries", return_value=self.runner):
            entry, sure = I.find("Google Chrome")
        self.assertIsNotNone(entry)
        self.assertTrue(sure)                             # الاسم الكامل يبقى مطابقة واثقة

    def test_unknown_installed_apps_keep_their_question(self):
        games = [I.Entry("Minecraft Launcher", "C:/.../Minecraft Launcher.lnk", "shortcut"),
                 I.Entry("Minecraft Dungeons", "C:/.../Minecraft Dungeons.lnk", "shortcut")]
        entry, sure = I.match("minecraft", games)
        self.assertFalse(sure, "ambiguous game names must ask, not auto-launch")


class TtsDspWiringTests(unittest.TestCase):
    """ربط Voice DSP بمسار النطق: plan + fallback آمن — تعمل على المنصتين (لا PowerShell فعليًا)."""

    class _Proc:
        returncode = 0

        def __init__(self):
            self.stdin = self._Stdin()
            self.killed = False

        class _Stdin:
            data = b""

            def write(self, d):
                self.data += d

            def close(self):
                pass

        def wait(self, timeout=None):
            return self.returncode

        def poll(self):
            return 0

        def kill(self):
            self.killed = True

    def _settings(self):
        from types import SimpleNamespace
        return SimpleNamespace(tts_enabled=True, tts_rate=0, tts_volume=100, tts_voice=None)

    def test_dsp_plan_only_for_profiles_needing_processing(self):
        from app.voice.studio import VoiceProfile
        from app.voice.tts import dsp_plan
        self.assertIsNone(dsp_plan(None))
        self.assertIsNone(dsp_plan(VoiceProfile("plain", "Plain")))          # pitch=0, register=mid
        bat = VoiceProfile("bat", "Batman", pitch=-5.0, register="very_low", effects=["deep", "rough"])
        semitones, effects = dsp_plan(bat)
        self.assertLessEqual(semitones, -5.0)     # pitch + إزاحة السجل، بحد ±12
        self.assertEqual(sorted(effects), ["deep", "rough"])
        tiny = VoiceProfile("t", "Tiny", pitch=0.4)   # تحت عتبة needs_processing ⇒ لا DSP
        self.assertIsNone(dsp_plan(tiny))

    def test_build_file_script_reads_path_from_stdin(self):
        from app.voice.tts import build_file_script, build_play_script
        s = build_file_script(0, 100, "ar", None)
        self.assertIn("[Console]::In.ReadLine()", s)
        self.assertIn("$s.SetOutputToWaveFile($o)", s)
        self.assertNotIn("{out}", s)
        self.assertIn("SoundPlayer($args[0])", build_play_script())

    def test_non_windows_always_uses_direct_stream(self):
        import sys as _sys
        from unittest import mock
        from app.voice.studio import VoiceProfile
        from app.voice.tts import SpeechOutput
        scripts = []

        def launch(script):
            scripts.append(script)
            return self._Proc()

        speech = SpeechOutput(self._settings(), launcher=launch)
        bat = VoiceProfile("bat", "Batman", pitch=-5.0, effects=["deep"])
        with mock.patch.object(_sys, "platform", "linux"):
            self.assertTrue(speech.speak("Hello NOVA", voice_profile=bat))
        self.assertEqual(len(scripts), 1)
        self.assertIn("$s.Speak($t)", scripts[0])           # بث مباشر، لا مسار ملفات
        self.assertNotIn("SetOutputToWaveFile", scripts[0])

    def test_windows_falls_back_to_direct_when_dsp_fails(self):
        import sys as _sys
        import tempfile as _tf
        from pathlib import Path
        from unittest import mock
        from app.voice.studio import VoiceProfile
        from app.voice.tts import SpeechOutput
        scripts, procs = [], []

        def launch(script):
            p = self._Proc()
            if "SetOutputToWaveFile" in script:
                p.returncode = 1                    # فشل التوليد ⇒ يجب الرجوع للبث المباشر
            scripts.append(script)
            procs.append(p)
            return p

        speech = SpeechOutput(self._settings(), launcher=launch)
        speech._dsp_wavs_dir = _tf.mkdtemp(prefix="nova dsp test ")
        bat = VoiceProfile("bat", "Batman", pitch=-5.0, effects=["deep"])
        with mock.patch.object(_sys, "platform", "win32"):
            self.assertTrue(speech.speak("Hello NOVA", voice_profile=bat))
        self.assertEqual(sum("SetOutputToWaveFile" in s for s in scripts), 1)
        self.assertIn("$s.Speak($t)", scripts[-1])              # البث المباشر كخطة احتياطية
        self.assertIn("en-*", scripts[-1])                      # نص إنجليزي ⇒ صوت en
        leftovers = [f for f in Path(speech._dsp_wavs_dir).iterdir()]
        self.assertEqual(leftovers, [], f"DSP temp files leaked: {leftovers}")
        speech.stop()


if __name__ == "__main__":
    unittest.main()