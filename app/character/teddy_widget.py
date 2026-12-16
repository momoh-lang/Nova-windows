"""الدب الروبوت الأرجواني الصغير (Purple Robot Bear) مع البوابة الأرجوانية. يستخدم نفس واجهة CharacterWidget (set_state/state)،
فيمكن استبداله بالقديم من الإعدادات (character_style = "orb").

حركات: Idle (تنفّس + رمش) · Listening (آذان منتصبة + موجات) · Thinking (عيون تتلفّت + نقاط + هوائي ينبض)
· Executing (ذراعان تكتبان + مؤشر دوّار) · Speaking (فم يتحرك) · Error (اهتزاز) · Sleeping (نوم + Z)
· Moving (قفزة صغيرة أثناء التنقل على سطح المكتب).

أمان: لو حدث أي خطأ أثناء الرسم يُسجَّل مرة واحدة ثم نرجع لرسم الشكل القديم تلقائيًا.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from app.character import bear3d, motion, sprites
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient

from app.character.character_widget import CharacterWidget, _alpha
from app.character.states import STATE_COLORS, NovaState
from app.utils.logger import get_logger

log = get_logger("nova.teddy")

FUR = QColor("#F8F5FC")           # فرو أبيض لؤلؤي؛ البنفسجي لهوية NOVA فقط
FUR_DARK = QColor("#D8D0E8")
FUR_LIGHT = QColor("#FFFFFF")
INNER_EAR = QColor("#B69AF4")
OUTLINE = QColor("#59418C")
METAL = QColor("#C4CBE0")
PORTAL_CORE = QColor("#1A0838")
PORTAL_MID = QColor("#7B2FF7")
PORTAL_RIM = QColor("#D9A8FF")


class TeddyCharacterWidget(CharacterWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._moving = False
        self._broken = False
        self._done_until = 0.0
        self._look = "reference"       # reference | rendered | drawn
        self._clips = {}               # state ← Clip (sprites.py)
        self._frames = {}              # state ← [QPixmap] (تُقصّ عند الحاجة)
        self._clips_loaded = False
        self._flat_only = False       # يصير True لو فشل الرسم المجسّم مرة (نرجع للقديم ولا ننهار)
        self._frame = None            # CompanionFrame من دورة الحياة (None = دب عادي بلا بوابة)

    def set_companion_frame(self, frame) -> None:
        """يستقبل لقطة الحركة (بوابة/حجم الدب) من نافذة NOVA. لا منطق هنا: رسم فقط."""
        self._frame = frame
        self.update()

    def _shade(self, p: QPainter, x: float, y: float, w: float, h: float, base: QColor) -> None:
        """كرة بتظليل شبه ثلاثي الأبعاد: إضاءة من أعلى اليسار + حافة أغمق."""
        g = QRadialGradient(QPointF(x + w * 0.34, y + h * 0.28), max(w, h) * 0.85)
        g.setColorAt(0.0, base.lighter(150))
        g.setColorAt(0.55, base)
        g.setColorAt(1.0, base.darker(150))
        p.setBrush(QBrush(g))
        p.drawEllipse(QRectF(x, y, w, h))

    def _draw_portal(self, p: QPainter, cx: float, cy: float, u: float, openness: float) -> None:
        if openness <= 0.01:
            return
        rx, ry = 30 * u * openness, 40 * u * openness
        # طبقتان من الهالة تعطيان البوابة عمقًا أوضح دون صور خارجية.
        glow = QRadialGradient(QPointF(cx, cy), ry * 1.9)
        glow.setColorAt(0.0, _alpha(PORTAL_RIM, 105 * openness))
        glow.setColorAt(0.42, _alpha(PORTAL_MID, 82 * openness))
        glow.setColorAt(1.0, _alpha(PORTAL_MID, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), rx * 2.0, ry * 1.85)
        inner_glow = QRadialGradient(QPointF(cx, cy), ry * 1.15)
        inner_glow.setColorAt(0.0, _alpha(PORTAL_MID, 72 * openness))
        inner_glow.setColorAt(1.0, _alpha(PORTAL_CORE, 0))
        p.setBrush(QBrush(inner_glow))
        p.drawEllipse(QPointF(cx, cy), rx * 1.45, ry * 1.35)
        disc = QRadialGradient(QPointF(cx, cy), ry)
        disc.setColorAt(0.0, _alpha(PORTAL_CORE, 255))
        disc.setColorAt(0.7, _alpha(PORTAL_MID, 230))
        disc.setColorAt(1.0, _alpha(PORTAL_RIM, 255))
        p.setBrush(QBrush(disc))
        p.drawEllipse(QPointF(cx, cy), rx, ry)
        # دوامات
        p.setBrush(Qt.NoBrush)
        for i in range(3):
            a = (self._angle * 2.2 + i * 120) % 360
            f = 0.85 - i * 0.22
            p.setPen(QPen(_alpha(PORTAL_RIM, 210 - i * 50), max(1.5, 1.1 * u), Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(cx - rx * f, cy - ry * f, rx * 2 * f, ry * 2 * f), int(a * 16), 95 * 16)
        # الحافة المتوهجة
        p.setPen(QPen(_alpha(PORTAL_RIM, 235), max(2.0, 1.6 * u)))
        p.drawEllipse(QPointF(cx, cy), rx, ry)
        # شرارات
        p.setPen(Qt.NoPen)
        for i in range(8):
            ang = math.radians(self._angle * 1.3 + i * 45)
            orbit = 1.12 + 0.10 * math.sin(self._t * 2.4 + i)
            sx, sy = cx + math.cos(ang) * rx * orbit, cy + math.sin(ang) * ry * orbit
            pulse = 0.35 + 0.65 * abs(math.sin(self._t * 3 + i * 0.7))
            p.setBrush(_alpha(QColor("#FFFFFF"), 185 * openness * pulse))
            p.drawEllipse(QPointF(sx, sy), (0.8 + 0.45 * pulse) * u, (0.8 + 0.45 * pulse) * u)

    def flash_done(self, seconds: float = 1.4) -> None:
        """حلقة خضراء قصيرة ✓ عند اكتمال المهمة بنجاح."""
        self._done_until = self._t + seconds

    def set_moving(self, moving: bool) -> None:
        self._moving = bool(moving)

    # ---------------------------------------------------------------- الرسم
    def _draw(self, p: QPainter):
        if self._broken:
            return super()._draw(p)
        try:
            self._draw_teddy(p)
        except Exception:
            log.exception("Teddy drawing failed; falling back to the orb character")
            self._broken = True
            p.resetTransform()
            super()._draw(p)

    def _draw_teddy(self, p: QPainter):
        w, h = self.width(), self.height()
        base = float(min(w, h))
        frame = self._frame
        if frame is not None and (frame.portal_open > 0.01 or frame.bear_scale < 0.999):
            u0 = base / 100.0
            self._draw_portal(p, w / 2.0, h * 0.56, u0, frame.portal_open)
            if frame.bear_scale <= 0.02:
                return
            p.save()
            p.setOpacity(max(0.0, min(1.0, frame.bear_scale * 1.6)))
            p.translate(w / 2.0, h * 0.56)
            p.rotate(frame.bear_spin)
            p.scale(frame.bear_scale, frame.bear_scale)
            p.translate(-w / 2.0, -h * 0.56)
            try:
                self._draw_bear_body(p)
            finally:
                p.restore()
            return
        self._draw_bear_body(p)

    def _draw_bear_body(self, p: QPainter):
        """دب مجسّم (هيكل مفاصل + منظور) يتحرك كالإنسان؛ لو فشل لأي سبب نرجع للرسم القديم بلا انهيار."""
        if self._draw_sprite(p):
            return
        if not self._flat_only:
            try:
                self._draw_bear3d(p)
                return
            except Exception:
                log.exception("3D bear failed; falling back to the flat bear")
                self._flat_only = True
        self._draw_bear_flat(p)

    @staticmethod
    def _tones(base: QColor, light: bool):
        """ألوان التظليل: الفاتح يميل لبنفسجي هادئ في الظل (كالصورة المرجعية)، والداكن يلمع قليلًا."""
        if light:
            return QColor(255, 255, 255), base, QColor(176, 160, 214)
        return base.lighter(165), base, base.darker(150)

    def _ball(self, p: QPainter, x: float, y: float, rx: float, ry: float, base: QColor, light: bool = False) -> None:
        hi, mid, lo = self._tones(base, light)
        g = QRadialGradient(QPointF(x - rx * 0.32, y - ry * 0.38), max(rx, ry) * 1.15)
        g.setColorAt(0.0, hi)
        g.setColorAt(0.5, mid)
        g.setColorAt(1.0, lo)
        p.setBrush(QBrush(g))
        p.drawEllipse(QRectF(x - rx, y - ry, rx * 2, ry * 2))

    # ---------- تسلسلات الصور المخبوزة (sprites.py) ----------
    def _load_clips(self) -> None:
        """يحمّل manifest فقط (رخيص)؛ إطارات كل مقطع تُقصّ عند أول استخدام وتُخزَّن (≈ 3–7 MB لكل مقطع كحد أقصى)."""
        self._clips = sprites.load_clips(sprites.dirs_for_look(self._look))
        self._frames = {}
        self._clips_loaded = True

    def _clip_frames(self, clip) -> list:
        frames = self._frames.get(clip.state)
        if frames is None:
            frames = []
            sheet = QPixmap(str(clip.path))
            if not sheet.isNull():
                for i in range(clip.frames):
                    frames.append(sheet.copy((i % clip.cols) * clip.fw, (i // clip.cols) * clip.fh, clip.fw, clip.fh))
            if len(frames) != clip.frames or any(f.isNull() for f in frames):
                frames = []                      # صورة تالفة: نتجاهل المقطع ونرسم بالكود
            self._frames[clip.state] = frames
        return frames

    def _sprite_key(self) -> str:
        if self._moving and "WALK" in self._clips:
            return "WALK"
        if self._t < self._done_until and "DONE" in self._clips:
            return "DONE"
        return self._state.value

    def set_look(self, look: str) -> None:
        """يبدّل المظهر فورًا بلا إعادة تشغيل (يفرّغ الإطارات المخزّنة ويعيد التحميل عند أول رسم)."""
        if look not in sprites.LOOKS:
            look = "reference"
        if look != self._look or not self._clips_loaded:
            self._look = look
            self._clips, self._frames = {}, {}
            self._clips_loaded = False
            self.update()

    def _drop_sprites(self) -> None:
        self._clips, self._frames = {}, {}

    def _draw_sprite(self, p: QPainter) -> bool:
        """يرسم إطار الحالة الحالية من الصور المخبوزة (مع مزج سلس بين إطارين). False = لا توجد صور فنرسم بالكود."""
        try:
            if not self._clips_loaded:
                self._load_clips()
            clip = self._clips.get(self._sprite_key())
            if clip is None:
                return False
            frames = self._clip_frames(clip)
            if not frames:
                self._clips.pop(clip.state, None)
                return False
            if clip.static:
                self._draw_static(p, frames[0])
                return True
            n = len(frames)
            if clip.loop or n == 1:
                pos = self._t * clip.fps
                i = int(pos) % n
                j = (i + 1) % n
            else:                                # مرة واحدة ثم يثبت على آخر إطار (مثل الخطأ)
                pos = min(self._state_time * clip.fps, n - 1.0)
                i = int(pos)
                j = min(i + 1, n - 1)
            f = pos - int(pos) if n > 1 and (clip.loop or i < n - 1) else 0.0
            w, h = self.width(), self.height()
            base = float(min(w, h))
            u = base / 98.0
            rect = QRectF(w / 2.0 - base / 2.0, h / 2.0 - base / 2.0, base, base)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            pose = bear3d.compute_pose(self._state.value, self._t, self._state_time, bool(self._moving),
                                       self._t < self._done_until)
            self._draw_floor_shadow(p, w / 2.0, h * 0.5 - bear3d.FIG_CY * u + 1.0 * u, u, pose)
            p.drawPixmap(rect, frames[i], QRectF(frames[i].rect()))
            if f > 0.02 and j != i:
                p.setOpacity(f)
                p.drawPixmap(rect, frames[j], QRectF(frames[j].rect()))
                p.setOpacity(1.0)
            ox, oy = w / 2.0, h * 0.5 - bear3d.FIG_CY * u + 1.0 * u
            head, hand_r = self._anchors(pose, ox, oy, u)
            self._draw_state_icons(p, ox, oy, u, head, hand_r, pose)
            return True
        except Exception:
            log.exception("sprite playback failed; using the procedural bear")
            self._drop_sprites()
            self._clips_loaded = True            # لا نعيد المحاولة كل إطار
            return False

    def _draw_static(self, p: QPainter, pm) -> None:
        """صورة واحدة شفافة (bear.png أو صورة حالة): تُرسم بنسبتها الأصلية وتُحرَّك بـmotion.static_motion، مع أيقونات الحالة."""
        w, h = self.width(), self.height()
        base = float(min(w, h))
        pw, ph = float(pm.width()), float(pm.height())
        box = base * 0.90
        sc = min(box / max(pw, 1.0), box / max(ph, 1.0))
        dw, dh = pw * sc, ph * sc
        left, top = w / 2.0 - dw / 2.0, base * 0.95 - dh
        t = self._t
        done = t < self._done_until
        m = motion.static_motion(self._state.value, t, self._state_time, done, bool(self._moving))
        pivot = QPointF(w / 2.0, base * 0.95)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        u = base / 98.0
        pose = bear3d.compute_pose(self._state.value, t, self._state_time, bool(self._moving), done)
        self._draw_floor_shadow(p, w / 2.0, pivot.y() - 18 * u, u, pose)
        p.save()
        p.translate(pivot.x() + m.dx * base, pivot.y() + m.dy * base)
        p.rotate(m.rot)
        p.scale(m.sx, m.sy)
        p.translate(-pivot.x(), -pivot.y())
        p.drawPixmap(QRectF(left, top, dw, dh), pm, QRectF(pm.rect()))
        p.restore()
        head = (w / 2.0, top + dh * 0.32, dw * 0.30, dw * 0.30)
        hand = (w / 2.0 + dw * 0.22, top + dh * 0.74)
        self._draw_state_icons(p, w / 2.0, pivot.y() - 21 * u, u, head, hand, pose)

    @staticmethod
    def _anchors(pose, ox: float, oy: float, u: float):
        """موضع الرأس واليد اليمنى على الشاشة (لتوضع الأيقونات والشارة) من نفس الهيكل الذي خُبزت منه الصور."""
        head, hand = None, None
        for d in bear3d.project(bear3d.build_prims(pose, 0.0)):
            if d.kind == "ball" and d.color == "fur" and (head is None or d.rx * u > head[2]):
                head = (ox + d.x * u, oy + d.y * u, d.rx * u, d.ry * u)
            if d.kind == "ball" and d.extra[:2] == ("hand", 1):
                hand = (ox + d.x * u, oy + d.y * u)
        return head, hand

    def _draw_floor_shadow(self, p: QPainter, ox: float, oy: float, u: float, pose) -> None:
        lift = max(0.0, -pose.bob)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, int(max(18, 46 - lift * 5))))
        sw = (24 - lift * 1.2) * u
        p.drawEllipse(QRectF(ox - sw, oy + 18 * u, sw * 2, 6 * u))

    def _draw_bear3d(self, p: QPainter):
        w, h = self.width(), self.height()
        base = float(min(w, h))
        u = base / 98.0                                    # الشكل ≈ 84 وحدة طولًا + هامش للأيقونات
        st = self._state
        t = self._t
        PURPLE = QColor(160, 100, 255)
        pose = bear3d.compute_pose(st.value, t, self._state_time, bool(self._moving), t < self._done_until)
        drawn = bear3d.project(bear3d.build_prims(pose, t))
        ox, oy = w / 2.0, h * 0.5 - bear3d.FIG_CY * u + 1.0 * u
        colors = {"fur": QColor(248, 244, 252), "fur_light": QColor(255, 255, 255), "fur_dark": QColor(214, 205, 232),
                  "ear_in": QColor(150, 110, 240), "dark": QColor(34, 24, 66), "nose": QColor(42, 24, 70),
                  "hood": QColor(26, 26, 44), "hp": QColor(36, 34, 64), "iris": QColor(92, 70, 232),
                  "pad": QColor(150, 100, 240), "cheek": QColor(255, 150, 205, 120), "accent": PURPLE,
                  "metal": METAL}
        self._draw_floor_shadow(p, ox, oy, u, pose)          # ظل عائم: أصغر كلما ارتفع الدب
        glow = 0.6 + 0.4 * math.sin(t * 3.0)
        p.setPen(Qt.NoPen)
        head = None
        hand_r = None
        for d in drawn:
            x, y, rx, ry = ox + d.x * u, oy + d.y * u, d.rx * u, d.ry * u
            col = colors.get(d.color, colors["fur"])
            if d.kind == "ball":
                p.setPen(Qt.NoPen)
                self._ball(p, x, y, rx, ry, col, d.color in ("fur", "fur_light", "fur_dark"))
                if d.color == "fur" and (head is None or rx > head[2]):
                    head = (x, y, rx, ry)
                if d.extra and d.extra[0] == "hand" and d.extra[1] == 1:
                    hand_r = (x, y)
            elif d.kind == "dot":
                p.setPen(Qt.NoPen)
                if d.extra and d.extra[0] == "logo":
                    g = QRadialGradient(QPointF(x, y), rx * 2.4)
                    g.setColorAt(0.0, _alpha(PURPLE, 230 * glow))
                    g.setColorAt(1.0, _alpha(PURPLE, 0))
                    p.setBrush(QBrush(g))
                    p.drawEllipse(QPointF(x, y), rx * 2.4, ry * 2.4)
                    p.setBrush(QColor(40, 30, 90))
                    p.drawEllipse(QPointF(x, y), rx * 1.05, ry * 1.05)
                    p.setBrush(_alpha(PURPLE, 255))
                    p.save()
                    p.translate(x, y)
                    p.rotate(45)
                    p.drawRect(QRectF(-rx * 0.45, -rx * 0.45, rx * 0.9, rx * 0.9))
                    p.restore()
                else:
                    p.setBrush(col)
                    p.drawEllipse(QPointF(x, y), rx, ry)
            elif d.kind == "text":
                px = int(rx * 0.42 * 2.0)
                if px >= 6:
                    f = QFont("Segoe UI", 1)
                    f.setPixelSize(px)
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(_alpha(QColor(235, 225, 255), 230))
                    p.drawText(QRectF(x - rx * 1.3, y - ry * 1.4, rx * 2.6, ry * 2.8), Qt.AlignCenter, "NOVA")
            elif d.kind == "ring":
                lvl = 1.0 if st != NovaState.SLEEPING else 0.35
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(_alpha(PURPLE, 70 * glow * lvl), max(3.0, 2.8 * u)))
                p.drawEllipse(QPointF(x, y), rx, ry)
                p.setPen(QPen(_alpha(QColor(200, 160, 255), 235 * lvl), max(1.3, 1.1 * u)))
                p.drawEllipse(QPointF(x, y), rx, ry)
            elif d.kind == "eye":
                mode, openness, look, side = d.extra
                dark = QColor(34, 24, 66)
                if mode == "closed":
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(dark, max(1.6, 1.3 * u), Qt.SolidLine, Qt.RoundCap))
                    p.drawArc(QRectF(x - rx, y - ry * 0.45, rx * 2, ry * 0.9), 200 * 16, 140 * 16)
                elif mode == "happy":
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(dark, max(1.8, 1.5 * u), Qt.SolidLine, Qt.RoundCap))
                    p.drawArc(QRectF(x - rx, y - ry * 0.2, rx * 2, ry * 1.1), 20 * 16, 140 * 16)
                else:
                    eh = max(ry * openness, 0.9 * u)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(28, 22, 70))
                    p.drawEllipse(QPointF(x, y), rx, eh)
                    lx = x + look * rx * 0.12
                    ig = QRadialGradient(QPointF(lx, y + eh * 0.25), eh)
                    ig.setColorAt(0.0, QColor(140, 110, 255))
                    ig.setColorAt(0.7, QColor(92, 70, 232))
                    ig.setColorAt(1.0, QColor(60, 40, 170))
                    p.setBrush(QBrush(ig))
                    p.drawEllipse(QPointF(lx, y), rx * 0.88, eh * 0.9)
                    p.setBrush(QColor(15, 10, 40))
                    p.drawEllipse(QPointF(lx, y + eh * 0.05), rx * 0.42, eh * 0.42)
                    p.setBrush(QColor(255, 255, 255, 245))
                    p.drawEllipse(QPointF(x - rx * 0.30, y - eh * 0.36), rx * 0.27, eh * 0.23)
                    p.drawEllipse(QPointF(x + rx * 0.32, y + eh * 0.40), rx * 0.12, eh * 0.10)
                    if mode == "sad":
                        p.setPen(QPen(dark, max(1.4, 1.1 * u), Qt.SolidLine, Qt.RoundCap))
                        p.drawLine(QPointF(x - rx, y - eh * 1.15 + side * 1.6 * u), QPointF(x + rx, y - eh * 1.55 - side * 1.6 * u))
            elif d.kind == "mouth":
                mode, opn = d.extra
                mp = QPen(QColor(60, 36, 90), max(1.4, 1.0 * u), Qt.SolidLine, Qt.RoundCap)
                if mode == "open":
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(92, 38, 70))
                    p.drawEllipse(QRectF(x - rx * 0.85, y - ry * 0.3, rx * 1.7, ry * (0.6 + 1.5 * opn)))
                    p.setBrush(QColor(255, 130, 160))
                    p.drawEllipse(QRectF(x - rx * 0.5, y + ry * (0.15 + 0.9 * opn), rx, ry * 0.6))
                elif mode == "dots":
                    p.setPen(Qt.NoPen)
                    for i in range(3):
                        p.setBrush(_alpha(PURPLE, 80 + 175 * max(0.0, math.sin(t * 5 - i * 0.9))))
                        p.drawEllipse(QPointF(x + (i - 1) * rx * 0.6, y), 1.0 * u, 1.0 * u)
                elif mode == "flat":
                    p.setPen(mp)
                    p.drawLine(QPointF(x - rx * 0.6, y), QPointF(x + rx * 0.6, y))
                else:
                    p.setPen(mp)
                    p.setBrush(Qt.NoBrush)
                    if mode == "sad":
                        p.drawArc(QRectF(x - rx, y, rx * 2, ry * 1.4), 30 * 16, 120 * 16)
                    else:
                        p.drawArc(QRectF(x - rx * 0.55, y - ry * 0.8, rx * 1.1, ry * 1.5), 200 * 16, 140 * 16)
                        p.drawArc(QRectF(x, y - ry * 0.8, rx * 1.1, ry * 1.5), 200 * 16, 140 * 16)
        self._draw_state_icons(p, ox, oy, u, head, hand_r, pose)

    def _draw_state_icons(self, p: QPainter, ox: float, oy: float, u: float, head, hand_r, pose) -> None:
        """أيقونات الحالة (موجات صوت، فقاعة تفكير/كلام، لابتوب، تحذير، Z، شارة ✓ وشرارات) كما في الصورة المرجعية."""
        st, t = self._state, self._t
        PURPLE = QColor(160, 100, 255)
        hx, hy, hr = (head[0], head[1], head[2]) if head else (ox, oy - 14 * u, 22 * u)
        ix, iy = hx + hr * 0.98, hy - hr * 0.78            # ركن الأيقونات أعلى يمين الرأس
        p.setBrush(Qt.NoBrush)
        if st == NovaState.LISTENING:
            for i in range(3):
                r = (4.5 + 3.2 * i) * u
                a = 90 + 150 * max(0.0, math.sin(t * 5 - i * 0.8))
                p.setPen(QPen(_alpha(PURPLE, a), max(1.6, 1.4 * u), Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(ix - r + 4 * u, iy + 4 * u - r, r * 2, r * 2), -50 * 16, 100 * 16)
        elif st == NovaState.THINKING:
            p.setPen(QPen(_alpha(PURPLE, 230), max(1.4, 1.1 * u)))
            p.setBrush(QColor(30, 24, 70, 190))
            for dx, dy, r in ((-3.5, 10.5, 1.4), (-1.0, 7.5, 2.0)):
                p.drawEllipse(QPointF(ix + dx * u, iy + dy * u), r * u, r * u)
            for dx, dy, r in ((0, 0, 5.2), (-5.0, 1.8, 3.6), (5.0, 1.8, 3.6), (0, 3.2, 4.0)):
                p.drawEllipse(QPointF(ix + dx * u, iy + dy * u), r * u, r * u)
            p.setPen(Qt.NoPen)
            for i in range(3):
                p.setBrush(_alpha(QColor(220, 200, 255), 90 + 165 * max(0.0, math.sin(t * 4 - i * 0.9))))
                p.drawEllipse(QPointF(ix + (i - 1) * 3.0 * u, iy + 2.2 * u), 0.95 * u, 0.95 * u)
        elif st == NovaState.SPEAKING:
            p.setPen(QPen(_alpha(PURPLE, 235), max(1.4, 1.1 * u)))
            p.setBrush(QColor(30, 24, 70, 200))
            p.drawRoundedRect(QRectF(ix - 5 * u, iy - 5 * u, 15 * u, 12 * u), 4 * u, 4 * u)
            p.drawLine(QPointF(ix - 2 * u, iy + 7 * u), QPointF(ix - 5 * u, iy + 11 * u))
            p.setBrush(Qt.NoBrush)
            for i in range(3):
                r = (1.6 + 1.7 * i) * u
                a = 100 + 150 * max(0.0, math.sin(t * 7 - i * 0.9))
                p.setPen(QPen(_alpha(QColor(220, 200, 255), a), max(1.2, 0.9 * u), Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(ix + 1.5 * u - r, iy + 1 * u - r, r * 2, r * 2), -45 * 16, 90 * 16)
        elif st == NovaState.ERROR:
            red = QColor(255, 70, 90)
            p.setPen(QPen(red, max(1.8, 1.5 * u), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            a = QPointF(ix + 2.5 * u, iy - 5.5 * u)
            b = QPointF(ix - 3.5 * u, iy + 5.0 * u)
            c = QPointF(ix + 8.5 * u, iy + 5.0 * u)
            p.drawLine(a, b)
            p.drawLine(b, c)
            p.drawLine(c, a)
            p.drawLine(QPointF(a.x(), a.y() + 4.2 * u), QPointF(a.x(), a.y() + 7.8 * u))
            p.drawPoint(QPointF(a.x(), a.y() + 9.4 * u))
        elif st == NovaState.SLEEPING:
            f = QFont("Segoe UI", 1)
            f.setBold(True)
            for i, (dx, dy, sz) in enumerate(((0, 0, 7), (6, -7, 9), (13, -15, 11))):
                f.setPixelSize(max(6, int(sz * u * 0.9)))
                p.setFont(f)
                p.setPen(_alpha(PURPLE, 90 + 150 * (0.5 + 0.5 * math.sin(t * 1.6 - i * 0.9))))
                p.drawText(QPointF(ix + dx * u, iy + dy * u + 6 * u), "Z" if i else "z")
        elif st == NovaState.EXECUTING:
            lw, lh = 34 * u, 22 * u
            lx, ly = ox - lw / 2, oy + 12 * u
            p.setPen(QPen(QColor(120, 90, 230), max(1.2, 1.0 * u)))
            p.setBrush(QColor(24, 20, 52))
            p.drawRoundedRect(QRectF(lx, ly, lw, lh), 3 * u, 3 * u)
            p.setPen(Qt.NoPen)
            g = QRadialGradient(QPointF(ox, ly + lh / 2), 9 * u)
            g.setColorAt(0.0, _alpha(PURPLE, 255))
            g.setColorAt(1.0, _alpha(PURPLE, 0))
            p.setBrush(QBrush(g))
            p.drawEllipse(QPointF(ox, ly + lh / 2), 9 * u, 9 * u)
            p.setBrush(QColor(235, 220, 255))
            p.drawEllipse(QPointF(ox, ly + lh / 2), 2.4 * u, 2.4 * u)
            p.setBrush(QColor(60, 50, 110))
            p.drawRoundedRect(QRectF(lx - 3 * u, ly + lh, lw + 6 * u, 2.4 * u), 1.2 * u, 1.2 * u)
        if t < self._done_until:                            # شارة ✓ وشرارات
            bx, by = (hand_r[0] + 1.5 * u, hand_r[1] - 5 * u) if hand_r else (ox + 12 * u, oy + 6 * u)
            g = QRadialGradient(QPointF(bx, by), 9 * u)
            g.setColorAt(0.0, _alpha(PURPLE, 200))
            g.setColorAt(1.0, _alpha(PURPLE, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(QPointF(bx, by), 9 * u, 9 * u)
            p.setBrush(QColor(80, 120, 255))
            p.drawEllipse(QPointF(bx, by), 5.2 * u, 5.2 * u)
            p.setPen(QPen(QColor(255, 255, 255), max(1.6, 1.4 * u), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(bx - 2.4 * u, by + 0.2 * u), QPointF(bx - 0.6 * u, by + 2.0 * u))
            p.drawLine(QPointF(bx - 0.6 * u, by + 2.0 * u), QPointF(bx + 2.6 * u, by - 2.0 * u))
            for i in range(5):
                ang = t * 2.2 + i * (2 * math.pi / 5)
                sx, sy = hx + math.cos(ang) * (hr * 1.25), hy + math.sin(ang) * (hr * 0.95)
                s = (1.6 + 1.2 * abs(math.sin(t * 6 + i))) * u
                p.setPen(QPen(_alpha(QColor(255, 220, 130), 230), max(1.2, 0.9 * u), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(sx - s, sy), QPointF(sx + s, sy))
                p.drawLine(QPointF(sx, sy - s), QPointF(sx, sy + s))

    def _draw_bear_flat(self, p: QPainter):
        """الرسم الثنائي الأبعاد القديم (احتياطي لو فشل المجسّم)."""
        w, h = self.width(), self.height()
        base = float(min(w, h))
        t = self._t
        st = self._state
        accent = QColor(STATE_COLORS[st])
        asleep = st == NovaState.SLEEPING

        cx = w / 2.0
        u = base / 100.0                       # وحدة قياس: 1% من حجم الودجت
        bob = math.sin(t * 1.6) * 0.8 * u if st == NovaState.IDLE else 0.0
        if st == NovaState.LISTENING:
            bob = math.sin(t * 5) * 0.6 * u
        hop = abs(math.sin(t * 9)) * 4 * u if self._moving else 0.0
        shake = math.sin(t * 55) * 2.2 * u * max(0.0, 1 - self._state_time / 1.2) if st == NovaState.ERROR else 0.0
        tilt = math.sin(t * 9) * 4 if self._moving else 0.0

        p.save()
        p.translate(cx + shake, h * 0.60 + bob - hop)
        p.rotate(tilt)
        p.scale(1, 1)

        # ظل
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(-24 * u, 33 * u + hop, 48 * u, 7 * u))

        pen = QPen(OUTLINE, max(1.5, 1.2 * u))
        pen.setJoinStyle(Qt.RoundJoin)

        # --- الجسم
        p.setPen(pen)
        self._shade(p, -19 * u, 5 * u, 38 * u, 32 * u, FUR)
        self._shade(p, -11 * u, 12 * u, 22 * u, 20 * u, FUR_LIGHT)
        # لوحة الصدر (تضيء بلون الحالة)
        panel = QRectF(-5 * u, 17 * u, 10 * u, 9 * u)
        p.setBrush(QColor("#2A2F3A"))
        p.drawRoundedRect(panel, 2 * u, 2 * u)
        pulse = 0.55 + 0.45 * math.sin(t * (8 if st == NovaState.EXECUTING else 3))
        p.setPen(Qt.NoPen)
        p.setBrush(_alpha(accent, (110 if asleep else 255) * pulse))
        if st == NovaState.EXECUTING:
            p.drawPie(QRectF(-3.5 * u, 18.5 * u, 7 * u, 6 * u), int(-self._angle * 16), 120 * 16)
        else:
            p.drawEllipse(QPointF(0, 21.5 * u), 2.3 * u, 2.3 * u)

        # --- الأرجل
        p.setPen(pen)
        walk = math.sin(t * 9) * 2 * u if self._moving else 0
        self._shade(p, -17 * u, 31 * u + walk, 13 * u, 9 * u, FUR)
        self._shade(p, 4 * u, 31 * u - walk, 13 * u, 9 * u, FUR)

        # --- الذراعان
        arm_l = arm_r = 0.0
        if st == NovaState.EXECUTING:
            arm_l, arm_r = math.sin(t * 14) * 5, -math.sin(t * 14) * 5
        elif st == NovaState.SPEAKING:
            arm_r = math.sin(t * 6) * 10 - 8
        elif st == NovaState.LISTENING:
            arm_l = -8
        for side, ang in ((-1, arm_l), (1, arm_r)):
            p.save()
            p.translate(side * 18 * u, 13 * u)
            p.rotate(side * 20 + ang * side)
            p.setPen(pen)
            self._shade(p, -4.5 * u, -2 * u, 9 * u, 16 * u, FUR)
            p.restore()

        # --- الرأس: الآذان
        ear_up = -10 if st == NovaState.LISTENING else (6 if asleep else 0)
        for side in (-1, 1):
            p.save()
            p.translate(side * 18 * u, -26 * u)
            p.rotate(side * ear_up)
            p.setPen(pen)
            self._shade(p, -8.5 * u, -8.5 * u, 17 * u, 17 * u, FUR)
            p.setPen(Qt.NoPen)
            p.setBrush(INNER_EAR)
            p.drawEllipse(QPointF(0, 0.5 * u), 4.8 * u, 4.8 * u)
            p.restore()

        # --- الهوائي (يجعله روبوتًا)
        sway = math.sin(t * 2) * 1.5 * u
        p.setPen(QPen(METAL, max(1.5, 1.0 * u)))
        p.drawLine(QPointF(0, -38 * u), QPointF(sway, -47 * u))
        glow = 0.5 + 0.5 * math.sin(t * (10 if st == NovaState.THINKING else 3))
        p.setPen(Qt.NoPen)
        p.setBrush(_alpha(accent, (90 if asleep else 120 + 135 * glow)))
        p.drawEllipse(QPointF(sway, -48 * u), 2.8 * u, 2.8 * u)
        p.setBrush(_alpha(accent, 255 if not asleep else 120))
        p.drawEllipse(QPointF(sway, -48 * u), 1.6 * u, 1.6 * u)

        # --- الرأس نفسه
        p.setPen(pen)
        self._shade(p, -26 * u, -42 * u, 52 * u, 46 * u, FUR)
        # الخطم
        self._shade(p, -11 * u, -14 * u, 22 * u, 16 * u, FUR_LIGHT)

        # --- العيون
        eye_y = -22 * u
        look = math.sin(t * 2.2) * 2.5 * u if st == NovaState.THINKING else 0.0
        blink = 0.1 if ((t % 4.0) > 3.88 and st in (NovaState.IDLE, NovaState.LISTENING, NovaState.SPEAKING)) else 1.0
        if asleep:
            blink = 0.0
        for side in (-1, 1):
            ex = side * 11 * u + look
            if st == NovaState.ERROR:
                p.setPen(QPen(OUTLINE, max(2.0, 1.6 * u), Qt.SolidLine, Qt.RoundCap))
                s = 3 * u
                p.drawLine(QPointF(ex - s, eye_y - s), QPointF(ex + s, eye_y + s))
                p.drawLine(QPointF(ex - s, eye_y + s), QPointF(ex + s, eye_y - s))
            elif blink == 0.0:
                p.setPen(QPen(OUTLINE, max(2.0, 1.5 * u), Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawArc(QRectF(ex - 3.5 * u, eye_y - 2 * u, 7 * u, 5 * u), 200 * 16, 140 * 16)
            else:
                eh = (6.5 if st == NovaState.LISTENING else 5.2) * u * blink
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#1B1B24"))
                p.drawEllipse(QRectF(ex - 3.4 * u, eye_y - eh / 2, 6.8 * u, max(eh, 0.8 * u)))
                p.setBrush(_alpha(accent, 235))                       # بريق بلون الحالة
                p.drawEllipse(QPointF(ex + 1.0 * u, eye_y - eh * 0.2), 1.2 * u, 1.2 * u)

        # --- الأنف والفم
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2A1250"))
        p.drawEllipse(QRectF(-3 * u, -11 * u, 6 * u, 4.2 * u))
        mouth_y = -5.5 * u
        mpen = QPen(OUTLINE, max(1.5, 1.1 * u), Qt.SolidLine, Qt.RoundCap)
        if st == NovaState.SPEAKING:
            open_h = (1.5 + 3.5 * abs(math.sin(t * 11))) * u
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4A1F1F"))
            p.drawEllipse(QRectF(-3.2 * u, mouth_y - 1 * u, 6.4 * u, open_h))
        elif st == NovaState.THINKING:
            p.setBrush(_alpha(accent, 230))
            for i in range(3):
                a = 80 + 175 * max(0.0, math.sin(t * 5 - i * 0.9))
                p.setBrush(_alpha(accent, a))
                p.drawEllipse(QPointF((i - 1) * 3.6 * u, mouth_y + 0.8 * u), 1.0 * u, 1.0 * u)
        elif st == NovaState.ERROR:
            p.setPen(mpen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-3.5 * u, mouth_y, 7 * u, 4 * u), 30 * 16, 120 * 16)
        elif st in (NovaState.EXECUTING, NovaState.SLEEPING):
            p.setPen(mpen)
            p.drawLine(QPointF(-2.5 * u, mouth_y + 1 * u), QPointF(2.5 * u, mouth_y + 1 * u))
        else:
            p.setPen(mpen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-4 * u, mouth_y - 1.5 * u, 8 * u, 5 * u), 200 * 16, 140 * 16)

        # --- خدود
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 130, 220, 80))
        for side in (-1, 1):
            p.drawEllipse(QPointF(side * 17 * u, -9 * u), 3.4 * u, 2.2 * u)
        p.restore()

        self._draw_overlays(p, h * 0.60 - 14 * u, h * 0.60 - 6 * u)

    def _draw_overlays(self, p: QPainter, head_y: float, mid_y: float):
        """موجات الاستماع، علامة ✓، وحروف Z: مشتركة بين الرسم المجسّم والاحتياطي."""
        w, h = self.width(), self.height()
        base = float(min(w, h))
        u = base / 100.0
        t = self._t
        st = self._state
        accent = QColor(STATE_COLORS[st])
        asleep = st == NovaState.SLEEPING
        cx = w / 2.0
        # --- موجات الاستماع حول الرأس
        if st == NovaState.LISTENING:
            p.setBrush(Qt.NoBrush)
            for i in range(3):
                phase = ((t * 0.9) + i / 3.0) % 1.0
                p.setPen(QPen(_alpha(accent, 170 * (1 - phase)), max(1.5, 0.8 * u)))
                r = (30 + 14 * phase) * u
                p.drawEllipse(QPointF(cx, head_y), r, r * 0.9)

        # --- إشارة اكتمال المهمة
        if self._t < self._done_until:
            frac = max(0.0, (self._done_until - self._t) / 1.4)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(76, 217, 100, int(230 * frac)), max(2.0, 1.6 * u)))
            r = (34 + 6 * (1 - frac)) * u
            p.drawEllipse(QPointF(cx, mid_y), r, r)
            font = QFont("Segoe UI")
            font.setPixelSize(max(10, int(base * 0.16)))
            p.setFont(font)
            p.setPen(QColor(76, 217, 100, int(255 * frac)))
            p.drawText(QPointF(cx + 20 * u, head_y - 26 * u), "✓")

        # --- Z أثناء النوم
        if asleep:
            font = QFont("Segoe UI")
            for i in range(2):
                ph = ((t * 0.35) + i * 0.5) % 1.0
                font.setPixelSize(max(8, int(base * (0.09 + 0.05 * ph))))
                p.setFont(font)
                p.setPen(_alpha(accent, 200 * (1 - ph)))
                p.drawText(QPointF(cx + 24 * u + ph * 8 * u, head_y - 22 * u - ph * 18 * u), "Z")
