"""دب ثلاثي الأبعاد حقيقي (مجسّم برمجي) يتحرك كالإنسان: هيكل مفاصل + حركة أمامية (forward kinematics) + إسقاط منظوري.

بلا Qt وبلا ملفات نماذج: رياضيات صرفة تُختبر على أي جهاز، والودجت (teddy_widget.py) يرسم النتيجة فقط.

الإحداثيات (وحدات ≈ 1% من حجم الودجت): x يمين، y لأسفل، z نحو المشاهد. أصل الجسم عند الحوض.
التصميم (مرجع المستخدم): دب أبيض «تشيبي» برأس كبير، عينان بنفسجيتان كبيرتان، سماعة مضيئة، هودي أسود بشعار NOVA، وأخمص أرجواني.

الخطوات:  compute_pose(state, t, ...)  ← زوايا المفاصل (تنفّس، تمايل، التفات الرأس، رمش، تلويح، مشي ...)
          build_prims(pose, t)         ← كرات/أشكال ثلاثية الأبعاد (جسم، رأس، ذراعان بمرفقين، ساقان بركبتين، وجه)
          project(prims)               ← إسقاط منظوري + ترتيب بالعمق (الأبعد أولًا)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

Vec = Tuple[float, float, float]
CAM_F = 280.0          # بُعد الكاميرا البؤري (أكبر = منظور أخف)
CAM_PITCH = 0.10       # الكاميرا تنظر من فوق قليلًا فيظهر الحجم
FIG_CY = -21.0         # مركز الشكل الرأسي (للتوسيط في الودجت)
FIG_H = 84.0           # ارتفاع الشكل الكلي تقريبًا


def rot_x(v: Vec, a: float) -> Vec:
    x, y, z = v
    c, s = math.cos(a), math.sin(a)
    return (x, y * c - z * s, y * s + z * c)


def rot_y(v: Vec, a: float) -> Vec:
    x, y, z = v
    c, s = math.cos(a), math.sin(a)
    return (x * c + z * s, y, -x * s + z * c)


def rot_z(v: Vec, a: float) -> Vec:
    x, y, z = v
    c, s = math.cos(a), math.sin(a)
    return (x * c - y * s, x * s + y * c, z)


def _add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a: Vec, k: float) -> Vec:
    return (a[0] * k, a[1] * k, a[2] * k)


@dataclass
class Pose:
    bob: float = 0.0              # ارتفاع الجسم (قفز/تنفّس)
    sway: float = 0.0             # إزاحة أفقية (نقل الوزن)
    body_yaw: float = 0.0
    lean: float = 0.0             # ميل الجسم للأمام
    breathe: float = 0.0          # تضخّم الصدر مع التنفّس
    head_yaw: float = 0.0
    head_pitch: float = 0.0
    head_roll: float = 0.0
    eyes: str = "open"            # open | closed | x
    blink: float = 1.0            # 0..1 انفتاح العين
    look_x: float = 0.0           # اتجاه البؤبؤ
    mouth: str = "smile"          # smile | open | flat | sad | dots
    mouth_open: float = 0.0
    antenna: float = 0.0
    # (pitch, roll, elbow, forearm_roll) لكل ذراع: [يسار الشكل, يمين الشكل]
    arms: Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]] = (
        (0.0, 0.14, 0.18, 0.0), (0.0, 0.14, 0.18, 0.0))
    # (hip_pitch, knee_bend) لكل ساق
    legs: Tuple[Tuple[float, float], Tuple[float, float]] = ((0.0, 0.0), (0.0, 0.0))
    leg_out: float = 0.0          # فتح الساقين للخارج (الجلوس)
    sitting: bool = False         # جالس والقدمان نحو المشاهد (يظهر الأخمص الأرجواني)


def compute_pose(state: str, t: float, state_time: float = 99.0, moving: bool = False, done: bool = False) -> Pose:
    """زوايا المفاصل لحالة معينة. `state` اسم NovaState (نص) حتى يبقى الملف بلا اعتماد على Qt.
    الوضع الأساسي: جالس عائم (أخمص القدمين نحو المشاهد كما في الصورة المرجعية)، ويقف ويمشي عند السحب."""
    p = Pose()
    p.sitting = not moving
    p.breathe = 0.04 * math.sin(t * 1.9)
    p.bob = -1.3 * math.sin(t * 1.5)                 # طفو خفيف
    p.antenna = math.sin(t * 2.0) * 2.0
    if state in ("IDLE", "LISTENING", "SPEAKING", "THINKING") and (t % 4.0) > 3.86:
        p.blink = 0.06                              # رمشة كل ~4 ثوانٍ
    sway = math.sin(t * 0.7)
    arms = [[0.55 + 0.04 * sway, 0.26, 0.85, 0.0], [0.55 - 0.04 * sway, 0.26, 0.85, 0.0]]   # يدان على الركبتين
    legs = [[1.5, 0.22], [1.5, 0.22]]
    p.leg_out = 0.30

    if state == "IDLE":
        p.sway = 0.8 * sway
        p.body_yaw = 0.08 * math.sin(t * 0.5)
        p.head_yaw = 0.26 * math.sin(t * 0.43) * (1 if math.sin(t * 0.17) > 0 else 0.4)
        p.head_pitch = 0.03 * math.sin(t * 0.9)
        p.look_x = 0.4 * math.sin(t * 0.43)
    elif state == "LISTENING":
        p.lean = 0.05
        p.head_roll = 0.17 + 0.03 * math.sin(t * 4)
        p.head_pitch = -0.04
        arms[1] = [2.4, 0.3, 0.6, 0.0]                    # يد ترتفع نحو الخد/السماعة
    elif state == "THINKING":
        p.head_yaw = -0.28 + 0.05 * math.sin(t * 2.2)
        p.head_pitch = -0.14
        p.look_x = 0.6
        arms[1] = [1.55, 0.05, 1.85 + 0.05 * math.sin(t * 3), 0.0]   # يد عند الذقن
        arms[0] = [0.65, 0.25, 1.25, 0.0]
        p.mouth = "dots"
    elif state == "EXECUTING":
        p.head_pitch = 0.16
        p.lean = 0.07
        a = math.sin(t * 13)
        arms[0] = [1.05 + 0.18 * a, 0.12, 0.95 + 0.2 * a, 0.0]
        arms[1] = [1.05 - 0.18 * a, 0.12, 0.95 - 0.2 * a, 0.0]
        p.mouth = "flat"
    elif state == "SPEAKING":
        g = math.sin(t * 3.1)
        p.head_pitch = 0.06 * math.sin(t * 5.2)
        p.head_yaw = 0.12 * math.sin(t * 1.7)
        arms[0] = [0.75 + 0.25 * g, 0.30, 1.0 + 0.2 * g, 0.0]
        arms[1] = [1.2 - 0.3 * g, 0.40, 1.1 - 0.2 * g, 0.0]   # يد ملوّحة تشير
        p.eyes = "happy"
        p.mouth = "open"
        p.mouth_open = abs(math.sin(t * 11))
    elif state == "ERROR":
        k = max(0.0, 1.0 - state_time / 1.4)
        p.head_yaw = math.sin(t * 16) * 0.45 * k
        p.head_pitch = 0.16
        p.head_roll = -0.08
        arms[0] = [0.5, 0.45, 1.1, 0.0]
        arms[1] = [0.5, 0.45, 1.1, 0.0]
        p.eyes = "sad"
        p.mouth = "sad"
    elif state == "SLEEPING":
        p.head_pitch = 0.5
        p.lean = 0.14
        p.eyes = "closed"
        p.breathe = 0.05 * math.sin(t * 1.1)
        p.antenna = 0.0
        p.mouth = "flat"
        arms = [[0.75, 0.2, 1.0, 0.0], [0.75, 0.2, 1.0, 0.0]]

    if done:                                                # اكتمل: يحمل شارة ✓ لصدره ويقفز فرحًا
        h = abs(math.sin(t * 7))
        p.bob = -3.0 * h
        arms[1] = [1.0, 0.12, 1.45, 0.0]
        arms[0] = [0.7, 0.28, 1.0, 0.0]
        p.eyes = "happy"
        p.mouth = "open"
        p.mouth_open = 0.5
        p.head_roll = 0.08

    if moving:                                              # يقف ويمشي أثناء السحب
        s = math.sin(t * 9)
        p.bob = -abs(math.sin(t * 9)) * 2.4
        legs[0] = [0.6 * s, max(0.0, -s) * 0.9]
        legs[1] = [-0.6 * s, max(0.0, s) * 0.9]
        p.leg_out = 0.06
        if state not in ("LISTENING", "THINKING", "SPEAKING", "EXECUTING") and not done:
            arms[0][0], arms[1][0] = -0.55 * s, 0.55 * s
            arms[0][2] = arms[1][2] = 0.25
        p.lean = max(p.lean, 0.04)

    p.arms = (tuple(arms[0]), tuple(arms[1]))               # type: ignore[assignment]
    p.legs = (tuple(legs[0]), tuple(legs[1]))               # type: ignore[assignment]
    return p


@dataclass
class Prim:
    kind: str                      # ball | dot | eye | mouth | rod | ring | text
    x: float
    y: float
    z: float
    rx: float
    ry: float
    color: str = "fur"             # مفتاح لوني يحوّله الودجت
    extra: tuple = ()
    end: Optional[Vec] = None      # لـ rod: نهاية القضيب


def _chain(prims: List[Prim], a: Vec, b: Vec, r0: float, r1: float, color: str, n: int = 8) -> None:
    for i in range(n + 1):
        f = i / n
        c = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)
        r = r0 + (r1 - r0) * f
        prims.append(Prim("ball", c[0], c[1], c[2], r, r, color))


def build_prims(pose: Pose, t: float = 0.0) -> List[Prim]:
    """يبني أشكال الدب (في إحداثيات العالم قبل الإسقاط)."""
    out: List[Prim] = []

    def body(v: Vec) -> Vec:
        v = rot_x(v, pose.lean)
        v = rot_y(v, pose.body_yaw)
        return (v[0] + pose.sway, v[1] + pose.bob, v[2])

    # --- الحوض والجذع (هودي أسود)
    br = 1.0 + pose.breathe
    c = body((0, -1, 0));      out.append(Prim("ball", *c, 12.5, 8.0, "hood"))
    c = body((0, -9, 0));      out.append(Prim("ball", *c, 14.0 * br, 13.5 * br, "hood"))
    c = body((0, -19, -4.5));  out.append(Prim("ball", *c, 11.5, 5.5, "hood"))          # ياقة القبعة
    c = body((0, -12.6, 10.6)); out.append(Prim("dot", *c, 3.4, 3.4, "accent", ("logo",)))
    c = body((0, -6.6, 11.0));  out.append(Prim("text", *c, 7.0, 2.4, "accent", ("NOVA",)))

    # --- الرأس الكبير (يدور حول الرقبة)
    neck: Vec = (0.0, -19.0, 0.0)

    def hrot(v: Vec) -> Vec:
        v = rot_y(v, pose.head_yaw)
        v = rot_x(v, pose.head_pitch)
        return rot_z(v, pose.head_roll)

    def head(v: Vec) -> Vec:
        return body(_add(neck, hrot(_add((0.0, -16.0, 0.0), v))))

    c = head((0, 0, 0)); out.append(Prim("ball", *c, 24.0, 21.0, "fur"))
    for dx, dy, r in ((-3.0, -20.6, 3.0), (3.2, -21.2, 3.4)):                        # خصلتان صغيرتان
        c = head((dx, dy, 3.0)); out.append(Prim("ball", *c, r, r * 0.85, "fur"))
    for side in (-1, 1):
        c = head((side * 17.0, -16.5, -2.0)); out.append(Prim("ball", *c, 8.2, 8.2, "fur"))
        c = head((side * 17.0, -16.8, 5.0));  out.append(Prim("dot", *c, 3.9, 4.1, "ear_in"))
    # السماعة: قوس فوق الرأس + كوبان مضيئان
    for i in range(41):
        a = math.pi * (1 - i / 40)
        c = head((math.cos(a) * 25.4, -math.sin(a) * 24.6 + 1.0, 1.5))
        out.append(Prim("ball", *c, 2.3, 2.3, "hp"))
    for side in (-1, 1):
        c = head((side * 24.0, 1.5, 1.0)); out.append(Prim("ball", *c, 5.8, 9.2, "hp"))
        c = head((side * 27.6, 1.5, 1.5)); out.append(Prim("ring", *c, 3.9, 6.8, "accent", ("cup", side)))
    # الوجه
    c = head((0, 7.5, 16.5)); out.append(Prim("ball", *c, 6.8, 5.2, "fur_light"))
    c = head((0, 5.4, 20.2)); out.append(Prim("dot", *c, 2.5, 1.8, "nose"))
    openness = pose.blink if pose.eyes in ("open", "sad") else 1.0
    for side in (-1, 1):
        c = head((side * 8.6, -1.5, 19.0))
        out.append(Prim("eye", *c, 5.6, 6.8, "iris", (pose.eyes, openness, pose.look_x, side)))
        c = head((side * 15.0, 6.5, 13.0)); out.append(Prim("dot", *c, 4.2, 2.7, "cheek"))
    c = head((0, 10.6, 18.8)); out.append(Prim("mouth", *c, 4.4, 3.0, "dark", (pose.mouth, pose.mouth_open)))

    # --- الذراعان: كم أسود ثم كف أبيضان
    for idx, side in enumerate((-1, 1)):
        pitch, roll, elbow, froll = pose.arms[idx]
        sl: Vec = (side * 13.5, -15.0, 0.0)
        sh = body(sl)
        d1 = rot_z(rot_x((0, 1, 0), pitch), -side * roll)
        el_l = _add(sl, _mul(d1, 8.0))
        d2 = rot_z(rot_x((0, 1, 0), pitch + elbow), -side * (roll + froll))
        wr_l = _add(el_l, _mul(d2, 7.5))
        el, wr = body(el_l), body(wr_l)
        out.append(Prim("ball", *sh, 5.4, 5.4, "hood"))
        _chain(out, sh, el, 4.8, 4.3, "hood")
        _chain(out, el, wr, 4.3, 3.9, "hood")
        out.append(Prim("ball", *wr, 4.8, 4.8, "fur", ("hand", side)))

    # --- الساقان: بنطال أسود وقدمان بيضاوان بأخمص أرجواني
    show_pads = pose.sitting
    for idx, side in enumerate((-1, 1)):
        hp, knee = pose.legs[idx]
        hip_l = (side * 6.5, 1.0, 0.0)
        d1 = rot_y(rot_x((0, 1, 0), hp), side * pose.leg_out)
        kn_l = _add(hip_l, _mul(d1, 7.5))
        d2 = rot_y(rot_x((0, 1, 0), hp - knee), side * pose.leg_out)
        an_l = _add(kn_l, _mul(d2, 6.5))
        hip, kn, an = body(hip_l), body(kn_l), body(an_l)
        _chain(out, hip, kn, 6.0, 5.4, "hood")
        _chain(out, kn, an, 5.4, 5.0, "hood")
        foot_l = _add(an_l, _mul(d2, 3.2))
        ft = body(foot_l)
        if show_pads:
            out.append(Prim("ball", *ft, 6.6, 6.6, "fur"))
            for ox, oy, rx_, ry_ in ((0.0, 1.2, 3.6, 3.0), (-3.0, -3.0, 1.4, 1.5), (0.0, -4.0, 1.4, 1.5), (3.0, -3.0, 1.4, 1.5)):
                pc = body(_add(foot_l, (ox + side * 0.0, oy, 5.9)))
                out.append(Prim("dot", *pc, rx_, ry_, "pad"))
        else:
            ft = body(_add(an_l, (0, 2.2, 3.8)))
            out.append(Prim("ball", *ft, 6.2, 3.8, "fur"))
    return out


@dataclass
class Drawn:
    kind: str
    x: float
    y: float
    z: float
    rx: float
    ry: float
    color: str
    extra: tuple = ()
    end: Optional[Tuple[float, float]] = None
    scale: float = 1.0
    idx: int = -1                  # ترتيب الشكل الأصلي في build_prims (للمُصيِّر غير المتصل)


def project(prims: List[Prim]) -> List[Drawn]:
    """إسقاط منظوري + ترتيب من الأبعد للأقرب. المخرج بإحداثيات (x يمين، y لأسفل) بوحدات الودجت."""
    def cam(v: Vec) -> Vec:
        return rot_x(v, CAM_PITCH)

    def persp(v: Vec) -> Tuple[float, float, float, float]:
        x, y, z = cam(v)
        s = CAM_F / max(CAM_F - z, 60.0)
        return x * s, y * s, z, s

    out: List[Drawn] = []
    for i, p in enumerate(prims):
        sx, sy, z, s = persp((p.x, p.y, p.z))
        end = None
        if p.end is not None:
            ex, ey, _, _ = persp(p.end)
            end = (ex, ey)
        out.append(Drawn(p.kind, sx, sy, z, p.rx * s, p.ry * s, p.color, p.extra, end, s, i))
    out.sort(key=lambda d: d.z)
    return out


def figure_bounds(drawn: List[Drawn]) -> Tuple[float, float, float, float]:
    xs0 = min(d.x - d.rx for d in drawn); xs1 = max(d.x + d.rx for d in drawn)
    ys0 = min(d.y - d.ry for d in drawn); ys1 = max(d.y + d.ry for d in drawn)
    return xs0, ys0, xs1, ys1
