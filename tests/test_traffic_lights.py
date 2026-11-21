# -*- coding: utf-8 -*-
"""
红绿灯绘制回归测试：悬停符号绘制不得抛 ValueError

背景：setBrush(Qt.NoPen) 在 PySide6 6.10 下无法解析参数，paintEvent 内
抛异常会跳过 painter.end()，泄漏的 painter 损坏 backing store，
下一次 flush 直接段错误（表现为鼠标悬停红绿灯时应用闪退）。

用法：QT_QPA_PLATFORM=offscreen python tests/test_traffic_lights.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 数据目录隔离：单文件 / discover / pytest 运行方式下
# 都不得读写真实用户数据（防止全量回归清空 %LOCALAPPDATA% 看板）
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication

_qapp = QApplication.instance() or QApplication([])

from app.views.traffic_lights import TrafficLights


class TrafficLightsPaintTest(unittest.TestCase):
    def setUp(self):
        self.tl = TrafficLights()
        self.pix = QPixmap(self.tl.size())
        self.pix.fill(Qt.transparent)

    def _paint_all_symbols(self):
        p = QPainter(self.pix)
        try:
            for i in range(3):
                self.tl._paint_symbol(p, i,
                                      self.tl._circle_rect(i).center())
        finally:
            p.end()

    def test_paint_symbols_do_not_raise(self):
        """三个悬停符号（✕/−/⤢）在真实 painter 上绘制不抛异常"""
        self._paint_all_symbols()  # 抛 ValueError 即失败

    def test_full_paint_event_with_hover(self):
        """悬停态走完整 paintEvent 不抛异常"""
        self.tl._hover = 1
        self.tl.grab()
        self.tl._hover = 2
        self.tl.grab()

    def test_geometry_contains_all_circles(self):
        for i in range(3):
            r = self.tl._circle_rect(i)
            self.assertTrue(r.right() <= self.tl.width())
            self.assertEqual(r.height(), 12)

    def test_hit_pad_reaches_24px_target(self):
        """C-4：命中区 12px 圆 + 2×HIT_PAD 外扩 ≥ 24px 可点击标准"""
        self.assertGreaterEqual(self.tl._circle_rect(0).width()
                                + 2 * self.tl._HIT_PAD, 24)

    def test_accessible_name_set_and_follows_language(self):
        """C-4：自绘三键靠 accessibleName 供读屏，随 reapply_texts 刷新"""
        from app import i18n
        self.assertTrue(self.tl.accessibleName())
        i18n.set_lang("en")
        try:
            self.tl.reapply_texts()
            en_name = self.tl.accessibleName()
        finally:
            i18n.set_lang("zh")
            self.tl.reapply_texts()
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in en_name),
                         f"英文读屏名仍含中文：{en_name}")
        self.assertTrue(self.tl.accessibleName())


class TrafficLightsSignalTest(unittest.TestCase):
    """C-10：三键信号、按住拖出反悔、命中区重叠按圆心归属（镜像
    test_window_controls 范式——此前三键的信号路径零护栏）"""

    def setUp(self):
        self.tl = TrafficLights()

    def tearDown(self):
        self.tl.deleteLater()

    def _press_release(self, press_pos, release_pos):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, press_pos,
                         Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        self.tl.mousePressEvent(ev)
        rel = QMouseEvent(QEvent.Type.MouseButtonRelease, release_pos,
                          Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        self.tl.mouseReleaseEvent(rel)

    def test_three_signals_emitted(self):
        got = {"close": [], "min": [], "zoom": []}
        self.tl.signal_close.connect(lambda: got["close"].append(1))
        self.tl.signal_minimize.connect(lambda: got["min"].append(1))
        self.tl.signal_zoom.connect(lambda: got["zoom"].append(1))
        for i, key in enumerate(("close", "min", "zoom")):
            c = self.tl._circle_rect(i).center()
            self._press_release(c, c)
            self.assertEqual(len(got[key]), 1, f"第 {i} 键未发信号")

    def test_drag_out_releases_cancels(self):
        """按住拖出圆外再松手：反悔，不发信号（对齐原生红绿灯）"""
        got = []
        self.tl.signal_close.connect(lambda: got.append(1))
        c = self.tl._circle_rect(0).center()
        outside = c + type(c)(self.tl.width(), 0)   # 拖到控件最右外
        self._press_release(c, outside)
        self.assertEqual(got, [], "拖出反悔仍触发了关闭")

    def test_overlap_zone_belongs_to_nearest_circle(self):
        """命中区重叠处（两圆间隙）：离哪个圆心近归哪个"""
        from PySide6.QtCore import QPointF
        gap_x = (self.tl._circle_rect(0).right()
                 + self.tl._circle_rect(1).left()) / 2   # 间隙中点
        # 中点向左偏 0.5px → 归左键；向右偏 0.5px → 归右键
        self.assertEqual(self.tl._index_at(QPointF(gap_x - 0.5, 7)), 0)
        self.assertEqual(self.tl._index_at(QPointF(gap_x + 0.5, 7)), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
