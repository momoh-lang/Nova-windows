"""كلمة التنبيه: المطابقة النصية، بوابة الصوت، ومحرك Vosk بمُعرِّف وهمي (بدون vosk ولا صوت ولا نماذج)."""
import json
import unittest

from app.audio.wake_word import (SENSITIVITY_MIN_CONF, SENSITIVITY_THRESHOLD as TH, VOSK_RATE, WakeEngineError,
                                 VoskWakeEngine, _VoiceGate, normalize, phrase_score)
from app.config.languages import get_language

EN, AR = "hey nova", "يا نوفا"


class Matching(unittest.TestCase):
    def test_normalize_unifies_arabic_variants_and_spacing(self):
        self.assertEqual(normalize("يا نوفة"), normalize("يا  نوفه"))
        self.assertEqual(normalize("أنا"), normalize("انا"))
        self.assertEqual(normalize("Hey,  NOVA!"), "heynova")
        self.assertEqual(normalize("[unk]"), "")
        self.assertEqual(normalize(""), "")

    def test_true_wake_phrases_pass_at_default_sensitivity(self):
        for text in ("hey nova", "Hey, Nova!", "hey novah", "ok hey nova please"):
            self.assertGreaterEqual(phrase_score(text, EN), TH["medium"], text)
        for text in ("يا نوفا", "يانوفا", "يا نوفه", "يا نوفة", "اه يا نوفا تعالي"):
            self.assertGreaterEqual(phrase_score(text, AR), TH["medium"], text)

    def test_unrelated_speech_does_not_pass(self):
        for text in ("stop", "okay let me go", "what time is it", "hello world", "a new vase"):
            self.assertLess(phrase_score(text, EN), TH["medium"], text)
        for text in ("انا في البيت", "كيف حالك", "يا نهى", "افتح الحاسبة"):
            self.assertLess(phrase_score(text, AR), TH["medium"], text)

    def test_empty_inputs(self):
        self.assertEqual(phrase_score("", EN), 0.0)
        self.assertEqual(phrase_score("hey nova", ""), 0.0)

    def test_sensitivity_ordering_is_monotonic(self):
        self.assertGreater(TH["low"], TH["medium"])
        self.assertGreater(TH["medium"], TH["high"])
        self.assertGreater(SENSITIVITY_MIN_CONF["low"], SENSITIVITY_MIN_CONF["medium"])

    # --- قيود معروفة (قِيست فعليًا) وُثّقت ولم تُعدَّل: لا صوت حقيقيًا لضبط العتبات بأمان على عتاد المستخدم.
    # التشابه على مستوى الحروف يعامل فرق حرف واحد في كلمة قصيرة كتطابق تقريبًا. المسار المتأثر هو
    # النص الحر (التعرف السحابي المعطّل افتراضيًا، أو نموذج Vosk بلا قاموس grammar). مع grammar يحصر Vosk المخرجات.
    @unittest.expectedFailure
    def test_KNOWN_LIMITATION_common_arabic_name_nofal_wakes_even_at_low_sensitivity(self):
        self.assertLess(phrase_score("يا نوفل", AR), TH["low"])

    @unittest.expectedFailure
    def test_KNOWN_LIMITATION_ma_nova_is_accepted(self):
        self.assertLess(phrase_score("ما نوفا", AR), TH["medium"])

    @unittest.expectedFailure
    def test_KNOWN_LIMITATION_they_know_a_lot_is_accepted_at_medium(self):
        self.assertLess(phrase_score("they know a lot", EN), TH["medium"])


def chunk(n=1):
    return b"\x01\x00" * 1600 * n


class VoiceGate(unittest.TestCase):
    def test_silence_is_not_fed(self):
        g = _VoiceGate(150)
        for _ in range(10):
            self.assertEqual(g.filter(chunk(), 10), ([], False))

    def test_preroll_is_included_when_speech_starts(self):
        g = _VoiceGate(150)
        quiet = [bytes([i]) * 4 for i in range(6)]
        for q in quiet:
            g.filter(q, 10)
        chunks, quiet_now = g.filter(b"LOUD", 500)
        self.assertEqual(chunks, quiet[-_VoiceGate.PREROLL_CHUNKS:] + [b"LOUD"])
        self.assertFalse(quiet_now)

    def test_hangover_then_reports_end_of_sentence_once(self):
        g = _VoiceGate(150)
        g.filter(b"LOUD", 500)
        flags = [g.filter(chunk(), 10)[1] for _ in range(_VoiceGate.HANGOVER_CHUNKS + 3)]
        self.assertEqual(flags.count(True), 1)
        self.assertTrue(flags[_VoiceGate.HANGOVER_CHUNKS - 1])
        self.assertEqual(g.filter(chunk(), 10), ([], False))

    def test_reset_clears_state(self):
        g = _VoiceGate(150)
        g.filter(b"LOUD", 500)
        g.reset()
        self.assertEqual(g.filter(chunk(), 10), ([], False))


class FakeRec:
    """مُعرِّف Vosk وهمي: يقرأ من نص مبرمج مشترك."""
    script = []
    instances = []

    def __init__(self, model, rate, grammar=None):
        self.grammar, self.resets, self.fed = grammar, 0, 0
        FakeRec.instances.append(self)

    def SetWords(self, v): pass
    def Reset(self): self.resets += 1

    def AcceptWaveform(self, pcm):
        self.fed += 1
        step = FakeRec.script.pop(0) if FakeRec.script else {"final": False, "partial": ""}
        if isinstance(step, Exception):
            raise step
        self.step = step
        return step.get("final", False)

    def Result(self): return json.dumps(self.step.get("result", {"text": ""}))
    def PartialResult(self): return json.dumps({"partial": self.step.get("partial", "")})


class FakeVosk:
    KaldiRecognizer = FakeRec


def make_engine(sensitivity="medium", phrase=EN, code="en"):
    FakeRec.script, FakeRec.instances = [], []
    eng = VoskWakeEngine([get_language(code)], {code: phrase}, sensitivity)
    eng._vosk = FakeVosk
    eng._models = {code: (object(), phrase)}
    return eng


def final(text, conf=0.95):
    words = [{"word": w, "conf": conf} for w in text.split()]
    return {"final": True, "result": {"text": text, "result": words}}


class VoskEngineWithFakeRecognizer(unittest.TestCase):
    def feed(self, eng, n=1, rms=500):
        out = None
        for _ in range(n):
            out = eng.feed(chunk(), VOSK_RATE, rms) or out
        return out

    def test_match_on_final_result(self):
        eng = make_engine()
        FakeRec.script = [final("hey nova")]
        m = self.feed(eng)
        self.assertIsNotNone(m)
        self.assertEqual((m.language, m.heard), ("en", "hey nova"))
        self.assertIn("hey nova", FakeRec.instances[0].grammar)            # القاموس المحصور

    def test_unknown_and_unrelated_text_do_not_match(self):
        for text in ("[unk]", "", "stop the music", "what time is it"):
            eng = make_engine()
            FakeRec.script = [final(text)]
            self.assertIsNone(self.feed(eng), text)

    def test_confidence_gate_depends_on_sensitivity(self):
        for sens, conf, expected in (("low", 0.7, False), ("medium", 0.7, True), ("medium", 0.4, False), ("high", 0.1, True)):
            eng = make_engine(sens)
            FakeRec.script = [final("hey nova", conf)] if sens != "high" else [{"final": False, "partial": "hey nova"}]
            self.assertEqual(self.feed(eng) is not None, expected, (sens, conf))

    def test_partial_results_only_used_in_high_sensitivity(self):
        eng = make_engine("medium")
        FakeRec.script = [{"final": False, "partial": "hey nova"}]
        self.assertIsNone(self.feed(eng))
        eng = make_engine("high")
        FakeRec.script = [{"final": False, "partial": "hey nova"}]
        self.assertIsNotNone(self.feed(eng))

    def test_silence_never_reaches_the_recognizer(self):
        eng = make_engine()
        FakeRec.script = [final("hey nova")]
        self.assertIsNone(self.feed(eng, n=20, rms=0))
        self.assertEqual(FakeRec.instances, [])                             # لم يُنشأ مُعرِّف أصلًا

    def test_recognizer_reset_after_a_match_and_after_sentence_end(self):
        eng = make_engine()
        FakeRec.script = [final("hey nova")]
        self.assertIsNotNone(self.feed(eng))
        self.assertGreaterEqual(FakeRec.instances[0].resets, 1)
        eng = make_engine()
        FakeRec.script = [{"final": False, "partial": ""}]
        self.feed(eng)
        before = FakeRec.instances[0].resets
        self.feed(eng, n=_VoiceGate.HANGOVER_CHUNKS, rms=0)
        self.assertEqual(FakeRec.instances[0].resets, before + 1)

    def test_recognizer_failure_becomes_a_typed_error(self):
        eng = make_engine()
        FakeRec.script = [RuntimeError("native crash")]
        with self.assertRaises(WakeEngineError):
            self.feed(eng)

    def test_arabic_phrase_through_the_engine(self):
        eng = make_engine(phrase=AR, code="ar")
        FakeRec.script = [final("يا نوفا")]
        m = self.feed(eng)
        self.assertEqual(m.language, "ar")

    def test_close_releases_models(self):
        eng = make_engine()
        FakeRec.script = [final("hey nova")]
        self.feed(eng)
        eng.close()
        self.assertEqual((eng._recs, eng._models), ({}, {}))


if __name__ == "__main__":
    unittest.main()
