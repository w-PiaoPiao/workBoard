# -*- coding: utf-8 -*-
"""工具栏与列头的自绘按钮族（自 board_view.py 纯移动拆出，A-4/4.1）

_HeaderMenuButton（列头 ⋯ 菜单钮）/ _GearButton（设置）/ _ThemeToggleButton
（深浅色，自绘月/日）/ _ElidedButton（标题超宽省略 + 全名 tooltip）/
_CalendarIconButton（📅 图标钮）。配色在 paintEvent 实时取 AppTheme，
reapply() 只触发重绘；文本按钮的省略在 resizeEvent 里重算。
"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy
from PySide6.QtWidgets import QPushButton, QWidget

from app.views.theme import AppTheme, to_qcolor
from app.views import icons


class _HeaderMenuButton(QPushButton):
    """列表头部自绘"⋯"按钮（无文本，避免样式表被全局 QPushButton 规则改写）

    幽灵模式：布局位置常驻（不改变列头高度），仅在列头悬停时绘制圆点，
    未点亮时对鼠标穿透（点击落到列头自身）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False
        self.setFixedSize(24, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("headerMenuBtn")
        self.reapply()

    def set_active(self, on: bool) -> None:
        if on == self._active:
            return
        self._active = on
        # 未点亮时穿透鼠标，避免"看不见却挡住列头拖拽/点击"
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not on)
        self.update()

    def paintEvent(self, event) -> None:
        if not self._active:
            return
        c = AppTheme.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        hovered = self.underMouse() or self.isDown()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c["text_secondary"])
                         if not hovered else QColor(c["text_primary"]))
        y = self.height() // 2
        x = self.width() // 2 - 1
        for i in (-1, 0, 1):
            painter.drawEllipse(x, y - 1 + i * 4, 3, 3)
        painter.end()

    def reapply(self) -> None:
        """配色由看板级样式表下发（#headerMenuBtn），此处仅重绘"""
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        from app.views.list_header import ListHeader   # 延迟：模块级会成环
        header = self.parent()
        if isinstance(header, ListHeader):
            header._start_rename(event)
            return
        super().mouseDoubleClickEvent(event)


class _GearButton(QPushButton):
    """自绘齿轮图标按钮（⚙ 字形在部分平台缺字形，改矢量绘制）"""

    # 环−孔布尔运算结果按控件尺寸缓存：paintEvent 每帧 subtracted 纯浪费
    # （同文件 _ThemeToggleButton._moon_path_cache 同款范式）
    _ring_cache: dict[tuple[int, int], QPainterPath] = {}

    def __init__(self, parent=None):
        super().__init__(parent)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        center = QPointF(w / 2, h / 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(AppTheme.colors()["text_primary"]))
        ring = self._ring_cache.get((w, h))
        if ring is None:
            outer = QPainterPath()
            outer.addEllipse(center, 5.2, 5.2)
            hole = QPainterPath()
            hole.addEllipse(center, 2.2, 2.2)
            ring = outer.subtracted(hole)
            if len(self._ring_cache) > 16:
                self._ring_cache.clear()
            self._ring_cache[(w, h)] = ring
        painter.drawPath(ring)
        for i in range(8):
            painter.save()
            painter.translate(center)
            painter.rotate(i * 45)
            painter.drawRect(QRectF(-1.4, -8.4, 2.8, 3.4))
            painter.restore()
        painter.end()


class _ThemeToggleButton(QPushButton):
    """自绘 日/月 图标的主题切换按钮（🌙/☀️ emoji 在部分平台缺字形，改矢量绘制）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "light"

    def set_mode(self, mode: str) -> None:
        if mode != self._mode:
            self._mode = mode
            self.update()

    # 月牙路径（含 subtracted 结果）按控件尺寸缓存：paintEvent 每次重建
    # QPainterPath + 布尔运算纯浪费
    _moon_path_cache: dict[tuple[int, int], QPainterPath] = {}

    def _moon_path(self) -> QPainterPath:
        """月牙路径按尺寸缓存：连 subtracted 布尔运算结果一并缓存，
        paintEvent 每帧只取不建"""
        key = (self.width(), self.height())
        path = self._moon_path_cache.get(key)
        if path is None:
            cx, cy = key[0] / 2, key[1] / 2
            full = QPainterPath()
            full.addEllipse(cx - 5.5, cy - 5.5, 11.0, 11.0)
            cut = QPainterPath()
            cut.addEllipse(cx - 1.5, cy - 8.0, 11.0, 11.0)
            path = full.subtracted(cut)
            self._moon_path_cache[key] = path
        return path

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        c = AppTheme.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        glyph = QColor(c["text_primary"])
        if self._mode == "light":
            # 浅色态显示月亮（点击切深色）
            moon = self._moon_path()
            painter.setPen(Qt.NoPen)
            painter.setBrush(glyph)
            painter.drawPath(moon)
        else:
            # 深色态显示太阳（点击切浅色）
            painter.setPen(Qt.NoPen)
            painter.setBrush(glyph)
            painter.drawEllipse(center, 4.0, 4.0)
            pen = QPen(glyph, 1.4)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            for i in range(8):
                angle = math.pi * i / 4
                cos_a, sin_a = math.cos(angle), math.sin(angle)
                painter.drawLine(
                    center + QPointF(cos_a * 6.2, sin_a * 6.2),
                    center + QPointF(cos_a * 8.4, sin_a * 8.4))
        painter.end()


class _ElidedButton(QPushButton):
    """宽度不足时省略号截断的按钮（看板名用）

    普通 QPushButton 的文字在宽度不足时会被硬裁（窄窗下看板名只剩
    "的看板"这种半截文本），故按实际宽度自行 elide。
    sizeHint 必须按**完整文本**算：若直接吃基类实现（基于已被 elide
    的短文本），文本一缩、sizeHint 跟着缩，会自我收缩成 "…"。
    """

    def __init__(self, text: str = "", parent=None, suffix: str = "",
                 max_width: int = 260):
        super().__init__(parent)
        self._full = text
        self._suffix = suffix
        self._max_width = max_width
        self.setSizePolicy(QSizePolicy.Policy.Maximum,
                           QSizePolicy.Policy.Fixed)
        # 最小宽 88 → 140。看板名是"我在哪块板"的唯一信号，而它是工具栏里
        # 唯一的弹性项（sizePolicy Maximum），空间一紧就先被压成「我的…」。
        # 88px 只够 2 个汉字 + 省略号，等于把这块信息让给了统计数字。
        # 抬到 140px（约 6 个汉字）后，空间不足时改由收纳逻辑先隐藏统计 /
        # 日历 / 导出等冗余入口——那些在别处还有出口。
        self.setMinimumWidth(140)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        natural = fm.horizontalAdvance(self._full + self._suffix) + 26
        return QSize(min(natural, self._max_width),
                     super().sizeHint().height())

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.updateGeometry()
        self._apply_elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        avail = self.width() - 24      # 减去左右内边距
        if avail <= 0:
            self.setText(self._full + self._suffix)
            return
        fm = self.fontMetrics()
        self.setText(fm.elidedText(self._full, Qt.ElideRight, avail)
                     + self._suffix)


class _CalendarIconButton(QPushButton):
    """自绘日历图标按钮（📅 是彩色 emoji，与同排的线性图标/文字按钮不同调）"""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(AppTheme.colors()["text_primary"]), 1.4)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        cx, cy = self.width() / 2, self.height() / 2
        body = QRectF(cx - 6.0, cy - 4.8, 12.0, 10.6)
        painter.drawRoundedRect(body, 2.0, 2.0)
        # 头部分隔线 + 两个挂钩（一眼区别于齿轮/月亮）
        painter.drawLine(QPointF(body.left(), cy - 1.6),
                         QPointF(body.right(), cy - 1.6))
        painter.drawLine(QPointF(cx - 3.4, cy - 7.0),
                         QPointF(cx - 3.4, cy - 4.8))
        painter.drawLine(QPointF(cx + 3.4, cy - 7.0),
                         QPointF(cx + 3.4, cy - 4.8))
        painter.end()


