"""إعدادات: تحويل صارم للقيم، تسامح مع الحقول التالفة، ترحيل الملفات القديمة، حفظ ذرّي، نسخة احتياطية للتالف."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from app.config import settings as S


class SettingsCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nova settings "))
        self.patches = [mock.patch.object(S, "SETTINGS_FILE", self.dir / "settings.json"),
                        mock.patch.object(S, "DATA_DIR", self.dir)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_release_version_metadata_is_603(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(app.__version__, "6.0.4")
        self.assertIn("v6.0.4", (root / "README.md").read_text(encoding="utf-8"))
        self.assertIn('MyAppVersion "6.0.4"', (root / "packaging" / "NOVA.iss").read_text(encoding="utf-8"))

    def write(self, text):
        (self.dir / "settings.json").write_text(text, encoding="utf-8")


class StrictBooleans(SettingsCase):
    def test_ollama_is_a_supported_optional_provider(self):
        self.assertEqual(S.AI_PROVIDERS, ("rules", "openai", "ollama"))
        settings = S.Settings(ai_provider="ollama")
        self.assertEqual(settings.ai_provider, "ollama")
        self.assertEqual(settings.ollama_model, "llama3")
        self.assertEqual(settings.ai_model, "gpt-4o-mini")

    def test_ollama_url_validation_rejects_hostname_confusion(self):
        for url in (
            "http://127.0.0.1.evil.example:11434/api/chat",
            "http://127.0.0.1@evil.example:11434/api/chat",
            "http://user:pass@127.0.0.1:11434/api/chat",
            "https://127.0.0.1:11434/api/chat",
            "ftp://localhost:11434/api/chat",
            "http://localhost:80/api/chat",
            "not-a-url",
        ):
            self.assertEqual(S.Settings(ollama_url=url).ollama_url, S.OLLAMA_DEFAULT_URL, url)

    def test_ollama_url_accepts_localhost_and_loopback(self):
        self.assertEqual(S.Settings(ollama_url="http://localhost:11434/api/chat").ollama_url,
                         "http://localhost:11434/api/chat")
        self.assertEqual(S.Settings(ollama_url="http://127.0.0.1:11434/api/chat").ollama_url,
                         "http://127.0.0.1:11434/api/chat")

    def test_low_performance_mode_defaults_off(self):
        self.assertFalse(S.Settings().low_performance_mode)

    def test_voice_profile_override_is_opt_in_and_persistent(self):
        self.assertFalse(S.Settings().voice_profile_overridden)
        s = S.Settings(active_voice_profile_id="voice_batman", voice_profile_overridden="true")
        self.assertTrue(s.voice_profile_overridden)
        s.save()
        loaded = S.Settings.load()
        self.assertTrue(loaded.voice_profile_overridden)
        self.assertEqual(loaded.active_voice_profile_id, "voice_batman")

    def test_voice_profile_override_rejects_invalid_boolean_safely(self):
        self.assertFalse(S.Settings(voice_profile_overridden="maybe").voice_profile_overridden)

    def test_safe_mode_defaults_off_and_accepts_legacy_missing_field(self):
        self.assertFalse(S.Settings().safe_mode)
        self.assertFalse(S.Settings._migrate({"schema_version": 4}).get("safe_mode", False))
        self.assertTrue(S.Settings(low_performance_mode="true").low_performance_mode)
        self.assertFalse(S.Settings(low_performance_mode="false").low_performance_mode)

    def test_string_false_does_not_enable_permissions(self):
        s = S.Settings(permissions={"keyboard": "false", "mouse": "0", "close_apps": "no", "web": "false"})
        self.assertFalse(s.permissions["keyboard"])
        self.assertFalse(s.permissions["mouse"])
        self.assertFalse(s.permissions["close_apps"])
        self.assertFalse(s.permissions["web"])         # الافتراضي True لكن المستخدم قال false صراحة

    def test_garbage_permission_value_falls_back_to_safe_default(self):
        s = S.Settings(permissions={"keyboard": [1], "mouse": {"x": 1}, "delete_files": "maybe"})
        self.assertFalse(s.permissions["keyboard"])
        self.assertFalse(s.permissions["mouse"])
        self.assertFalse(s.permissions["delete_files"])

    def test_commands_enabled_string_false(self):
        self.assertFalse(S.Settings(commands_enabled="false").commands_enabled)
        self.assertTrue(S.Settings(commands_enabled="true").commands_enabled)

    def test_dangerous_defaults_are_off(self):
        s = S.Settings()
        for k in ("close_apps", "delete_files", "keyboard", "mouse", "windows", "screenshots", "system_commands"):
            self.assertFalse(s.permissions[k], k)
        self.assertFalse(s.commands_enabled)
        self.assertFalse(s.screen_awareness_enabled)
        self.assertFalse(s.screen_ocr_enabled)
        self.assertFalse(s.game_assistant_enabled)
        self.assertFalse(s.log_command_details)


class FieldTolerance(SettingsCase):
    def test_bad_size_does_not_crash_and_is_clamped(self):
        self.assertEqual(S.Settings(character_size="abc").character_size, 110)
        self.assertEqual(S.Settings(character_size=99999).character_size, 500)
        self.assertEqual(S.Settings(character_size=-5).character_size, 80)
        self.assertEqual(S.Settings(character_size=float("nan")).character_size, 110)

    def test_bad_position_becomes_none_pair(self):
        s = S.Settings(pos_x="left", pos_y=10)
        self.assertIsNone(s.pos_x)
        self.assertIsNone(s.pos_y)

    def test_one_bad_field_keeps_the_rest(self):
        self.write(json.dumps({"always_on_top": False, "character_size": "big", "pos_x": 12, "pos_y": 34,
                               "tts_rate": "fast", "language_mode": "manual"}))
        s = S.Settings.load()
        self.assertFalse(s.always_on_top)
        self.assertEqual((s.pos_x, s.pos_y), (12, 34))

    def test_unknown_keys_ignored(self):
        self.write(json.dumps({"future_field": 1, "always_on_top": False}))
        self.assertFalse(S.Settings.load().always_on_top)


class Migration(SettingsCase):
    def test_old_settings_get_safe_low_performance_default(self):
        self.write(json.dumps({"schema_version": 3, "character_size": 150}))
        s = S.Settings.load()
        self.assertFalse(s.low_performance_mode)
        self.assertEqual(s.schema_version, S.SCHEMA_VERSION)

    def test_phase_3_5_file_loads_and_stays_safe(self):
        self.write(json.dumps({"always_on_top": True, "character_size": 240, "pos_x": 100, "pos_y": 200,
                               "wake_word_enabled": True, "privacy_mode": False}))
        s = S.Settings.load()
        self.assertEqual(s.character_size, 240)                # لا نغيّر اختيار المستخدم القديم
        self.assertFalse(s.commands_enabled)                   # الأوامر لا تُفعَّل تلقائيًا بالترحيل
        self.assertFalse(s.permissions["keyboard"])
        self.assertEqual(s.schema_version, S.SCHEMA_VERSION)

    def test_phase_4_file_keeps_user_permissions(self):
        self.write(json.dumps({"commands_enabled": True, "permissions": {"keyboard": True, "web": False},
                               "character_style": "orb", "schema_version": 2}))
        s = S.Settings.load()
        self.assertTrue(s.commands_enabled)
        self.assertTrue(s.permissions["keyboard"])
        self.assertFalse(s.permissions["web"])
        self.assertEqual(s.character_style, "orb")             # اختيار المستخدم يُحترم

    def test_migrate_is_idempotent(self):
        once = S.Settings._migrate({"wake_word_enabled": True})
        twice = S.Settings._migrate(once)
        self.assertEqual(once, twice)

    def test_bom_file_loads(self):
        (self.dir / "settings.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"always_on_top": False}).encode())
        self.assertFalse(S.Settings.load().always_on_top)


class CorruptAndSave(SettingsCase):
    def test_corrupt_file_is_backed_up_not_lost(self):
        self.write("{broken json")
        s = S.Settings.load()
        self.assertTrue(s.always_on_top in (True, False))      # افتراضي
        backups = list(self.dir.glob("settings.corrupt-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken json")

    def test_non_object_json_is_backed_up(self):
        self.write("[1, 2, 3]")
        S.Settings.load()
        self.assertEqual(len(list(self.dir.glob("settings.corrupt-*.json"))), 1)

    def test_missing_file_gives_defaults_without_backup(self):
        S.Settings.load()
        self.assertEqual(list(self.dir.glob("settings.corrupt-*.json")), [])

    def test_save_roundtrip_and_no_tmp_left(self):
        s = S.Settings(character_size=200, commands_enabled=True)
        s.permissions["keyboard"] = True
        s.save()
        self.assertFalse((self.dir / "settings.json.tmp").exists())
        r = S.Settings.load()
        self.assertEqual(r.character_size, 200)
        self.assertTrue(r.permissions["keyboard"])

    def test_saved_file_never_contains_secrets_fields(self):
        S.Settings().save()
        blob = (self.dir / "settings.json").read_text(encoding="utf-8").lower()
        self.assertNotIn("api_key", blob)
        self.assertNotIn("sk-", blob)

    def test_failed_save_does_not_raise_or_corrupt(self):
        S.Settings(character_size=222).save()
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            S.Settings(character_size=333).save()              # لا يرفع استثناء
        self.assertEqual(S.Settings.load().character_size, 222)


if __name__ == "__main__":
    unittest.main()
