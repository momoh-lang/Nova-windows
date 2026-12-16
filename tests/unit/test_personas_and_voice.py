"""Milestone 1 tests: persistent personas and independent voice profiles."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.persona.manager import Persona, PersonaManager
from app.voice.studio import VoiceProfile, VoiceProfileManager
from app.voice.tts import SpeechOutput


class PersonaManagerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nova personas "))
        self.path = self.root / "personas.json"

    def test_original_bear_is_default_and_persists_selection(self):
        manager = PersonaManager(self.path)
        self.assertEqual(manager.active().id, "nova_original")
        manager.add(Persona(id="studio_helper", name="Studio Helper", system_prompt="Be concise."))
        manager.select("studio_helper")
        reloaded = PersonaManager(self.path)
        self.assertEqual(reloaded.active().id, "studio_helper")
        self.assertEqual(reloaded.get("nova_original").visual_theme, "purple")

    def test_custom_persona_export_import_and_safe_delete(self):
        manager = PersonaManager(self.path)
        manager.add(Persona(id="editor", name="Editor", voice_profile_id="en_friendly"))
        export = self.root / "export.json"
        manager.export_to(export)
        other = PersonaManager(self.root / "other.json")
        self.assertEqual(other.import_from(export), 1)
        self.assertEqual(other.get("editor").voice_profile_id, "en_friendly")
        self.assertFalse(other.remove("nova_original"))
        self.assertTrue(other.remove("editor"))

    def test_invalid_or_oversized_persona_is_rejected(self):
        manager = PersonaManager(self.path)
        with self.assertRaises(ValueError):
            manager.add(Persona(id="../escape", name="bad"))
        with self.assertRaises(ValueError):
            manager.add(Persona(id="huge", name="bad", system_prompt="x" * 4001))


class VoiceProfileManagerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nova voices "))
        self.path = self.root / "voices.json"

    def test_builtin_profiles_are_independent_and_persist(self):
        manager = VoiceProfileManager(self.path)
        self.assertEqual(manager.get("windows_ar").language, "ar")
        manager.add(VoiceProfile(id="custom_en", name="Custom English", language="en", rate=3))
        manager.select("custom_en")
        reloaded = VoiceProfileManager(self.path)
        self.assertEqual(reloaded.active().id, "custom_en")
        self.assertEqual(reloaded.get("custom_en").rate, 3)

    def test_voice_values_are_clamped_and_builtins_cannot_be_removed(self):
        manager = VoiceProfileManager(self.path)
        profile = VoiceProfile(id="x", name="X", rate=99, volume=-4)
        manager.add(profile)
        self.assertEqual((manager.get("x").rate, manager.get("x").volume), (10, 0))
        self.assertFalse(manager.remove("windows_ar"))

    def test_corrupt_storage_falls_back_to_safe_defaults(self):
        self.path.write_text("not-json", encoding="utf-8")
        manager = VoiceProfileManager(self.path)
        self.assertIsNotNone(manager.get("windows_en"))

    def test_reply_voice_prefers_user_selection_then_persona_default(self):
        manager = VoiceProfileManager(self.path)
        manager.add(VoiceProfile(id="manual_voice", name="Manual Voice", language="auto"))

        self.assertEqual(manager.for_reply("manual_voice", "windows_ar").id, "manual_voice")
        self.assertEqual(manager.for_reply("missing_voice", "windows_ar").id, "windows_ar")
        self.assertEqual(manager.for_reply("missing_voice", "also_missing").id, manager.active().id)


class SpeechOutputTests(unittest.TestCase):
    def test_speak_uses_language_specific_voice_assignment(self):
        captured = {}

        class FakeStdin:
            def write(self, data):
                self.data = data

            def close(self):
                pass

        class FakeProcess:
            def __init__(self):
                self.stdin = FakeStdin()

            def poll(self):
                return 0

            def wait(self):
                return 0

            def kill(self):
                pass

        def launch(script):
            captured["script"] = script
            return FakeProcess()

        settings = SimpleNamespace(tts_enabled=True, tts_rate=0, tts_volume=100, tts_voice=None)
        profile = VoiceProfile(
            id="mapped_voice", name="Mapped Voice", language="auto",
            voice_names={"en": "NOVA English Voice", "ar": "NOVA Arabic Voice"},
        )
        speech = SpeechOutput(settings, launcher=launch)

        self.assertTrue(speech.speak("Hello NOVA", voice_profile=profile))
        self.assertIn("$s.SelectVoice('NOVA English Voice')", captured["script"])


if __name__ == "__main__":
    unittest.main()
