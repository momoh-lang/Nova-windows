"""هندسة الدب المجسّم وحركته (رياضيات صرفة). تتأكد أن الشكل يبقى داخل الودجت وأن الإيماءات منطقية (اليد ترتفع عند الاستماع...).
لا تثبت جمال الرسم على Windows؛ للمعاينة: tools/preview_bear3d.py ثم tests/windows_integration/demo_companion.py."""
import math
import unittest

from app.character import bear3d as B

STATES = ("IDLE", "LISTENING", "THINKING", "EXECUTING", "SPEAKING", "ERROR", "SLEEPING")


def frame(state, t, **kw):
    pose = B.compute_pose(state, t, kw.pop("state_time", 5.0), **kw)
    return pose, B.project(B.build_prims(pose, t))


def find(drawn, kind, color=None):
    return [d for d in drawn if d.kind == kind and (color is None or d.color == color)]


class Bear3D(unittest.TestCase):
    def test_everything_finite_and_inside_the_widget_for_all_states(self):
        for st in STATES:
            for moving in (False, True):
                for done in (False, True):
                    for k in range(0, 160):
                        t = k * 0.05
                        _, d = frame(st, t, moving=moving, done=done, state_time=t % 2)
                        for x in d:
                            self.assertTrue(all(math.isfinite(v) for v in (x.x, x.y, x.z, x.rx, x.ry)), st)
                        x0, y0, x1, y1 = B.figure_bounds(d)
                        self.assertGreater(x0, -42, (st, t)); self.assertLess(x1, 42, (st, t))
                        self.assertGreater(y0, -68, (st, t)); self.assertLess(y1, 26, (st, t))

    def test_prims_are_sorted_far_to_near(self):
        _, d = frame("IDLE", 1.0)
        zs = [x.z for x in d]
        self.assertEqual(zs, sorted(zs))

    def test_face_visible_when_facing_camera_and_hidden_when_turned_away(self):
        pose, d = frame("IDLE", 0.0)
        head = max(find(d, "ball", "fur"), key=lambda x: x.rx)           # أكبر كرة فرو = الرأس
        eyes = find(d, "eye")
        self.assertEqual(len(eyes), 2)
        self.assertTrue(all(e.z > head.z for e in eyes))                 # العينان أمام مركز الرأس (تُرسمان فوقه)
        pose.head_yaw = math.pi                                          # الرأس مدار للخلف
        d2 = B.project(B.build_prims(pose, 0.0))
        head2 = max(find(d2, "ball", "fur"), key=lambda x: x.rx)
        self.assertTrue(all(e.z < head2.z for e in find(d2, "eye")))     # خلف الرأس: يخفيها ترتيب العمق

    def hands(self, drawn):
        hs = [x for x in drawn if x.kind == "ball" and x.extra[:1] == ("hand",)]
        return sorted(hs, key=lambda x: x.extra[1])                      # [يسار الشكل (-1)، يمينه (+1)]

    def test_listening_raises_a_hand_to_the_headphones(self):
        _, idle = frame("IDLE", 0.0)
        _, listen = frame("LISTENING", 0.0)
        r_idle, r_listen = self.hands(idle)[1], self.hands(listen)[1]
        self.assertLess(r_listen.y, r_idle.y - 15)                       # أعلى بوضوح من وضع الراحة

    def test_celebration_brings_the_hand_up_to_the_chest_and_bounces(self):
        _, idle = frame("IDLE", 0.0)
        r_idle = self.hands(idle)[1]
        ys = []
        for k in range(40):
            t = k * 0.05
            _, d = frame("IDLE", t, done=True)
            h = self.hands(d)[1]
            ys.append(h.y)
            self.assertLess(abs(h.x), 18)                                # الشارة أمام الصدر لا بعيدًا
        self.assertLess(min(ys), r_idle.y - 4)
        bobs = {round(B.compute_pose("IDLE", k * 0.05, done=True).bob, 2) for k in range(40)}
        self.assertGreater(len(bobs), 8)                                 # يقفز فرحًا

    def test_design_matches_the_reference_elements(self):
        pose, d = frame("IDLE", 0.0)
        kinds = [(x.kind, x.color) for x in d]
        self.assertEqual(sum(1 for k, c in kinds if k == "ring"), 2)                   # حلقتا السماعة المضيئتان
        self.assertGreaterEqual(sum(1 for k, c in kinds if k == "ball" and c == "hp"), 30)   # قوس السماعة + الكوبان
        self.assertTrue(any(k == "text" for k, c in kinds))                            # كلمة NOVA على الهودي
        self.assertTrue(any(x.kind == "dot" and x.extra[:1] == ("logo",) for x in d))   # شعار الصدر
        self.assertEqual([x.color for x in d if x.kind == "eye"], ["iris", "iris"])     # عينان بنفسجيتان
        self.assertGreater(sum(1 for k, c in kinds if k == "ball" and c == "hood"), 20)  # هودي أسود
        head = max((x for x in d if x.kind == "ball" and x.color == "fur"), key=lambda x: x.rx)
        torso = max((x for x in d if x.kind == "ball" and x.color == "hood"), key=lambda x: x.rx)
        self.assertGreater(head.rx, torso.rx * 1.5)                                    # رأس كبير بأسلوب لطيف

    def test_sitting_shows_purple_paw_pads_and_standing_does_not(self):
        _, sit = frame("IDLE", 0.0)
        _, walk = frame("IDLE", 0.0, moving=True)
        self.assertEqual(sum(1 for x in sit if x.color == "pad"), 8)
        self.assertEqual(sum(1 for x in walk if x.color == "pad"), 0)

    def test_walking_swings_legs_in_opposition(self):
        p1 = B.compute_pose("IDLE", 0.17, moving=True)                   # sin(t*9) موجبة
        self.assertAlmostEqual(p1.legs[0][0], -p1.legs[1][0], places=6)
        self.assertGreater(abs(p1.legs[0][0]), 0.3)
        self.assertAlmostEqual(p1.arms[0][0], -p1.arms[1][0], places=6)  # الذراعان عكس بعضهما
        # الركبة لا تنثني للأمام أبدًا
        for k in range(100):
            q = B.compute_pose("IDLE", k * 0.03, moving=True)
            self.assertTrue(all(leg[1] >= 0 for leg in q.legs))

    def test_error_shakes_head_then_settles(self):
        early = max(abs(B.compute_pose("ERROR", k * 0.01, state_time=0.05).head_yaw) for k in range(100))
        late = max(abs(B.compute_pose("ERROR", k * 0.01, state_time=2.0).head_yaw) for k in range(100))
        self.assertGreater(early, 0.3)
        self.assertAlmostEqual(late, 0.0, places=6)
        self.assertEqual(B.compute_pose("ERROR", 0.0).eyes, "sad")

    def test_blink_happens_but_rarely(self):
        closed = sum(1 for k in range(4000) if B.compute_pose("IDLE", k * 0.01).blink < 0.5)
        self.assertTrue(0 < closed < 400)

    def test_sleep_closes_eyes_and_head_droops(self):
        p = B.compute_pose("SLEEPING", 1.0)
        self.assertEqual(p.eyes, "closed")
        self.assertGreater(p.head_pitch, 0.3)

    def test_speaking_mouth_moves_and_other_states_have_expected_mouths(self):
        opens = {round(B.compute_pose("SPEAKING", k * 0.02).mouth_open, 2) for k in range(100)}
        self.assertGreater(len(opens), 10)
        self.assertEqual(B.compute_pose("THINKING", 0).mouth, "dots")
        self.assertEqual(B.compute_pose("SPEAKING", 0).eyes, "happy")      # عينان مبتسمتان أثناء الكلام كالمرجع
        self.assertEqual(B.compute_pose("ERROR", 0).mouth, "sad")

    def test_limbs_have_elbows_and_knees(self):
        _, d = frame("EXECUTING", 0.3)
        self.assertGreater(len(find(d, "ball")), 90)                     # جذع + رأس + سماعة + ذراعان/ساقان مجزّأة


if __name__ == "__main__":
    unittest.main()
