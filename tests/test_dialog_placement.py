# -*- coding: utf-8 -*-
"""多屏弹窗定位回归测试。

覆盖：
- compute_dialog_rect：副屏在右/左/上（负坐标）、副屏更小、弹窗过大、锚点无效；
- fit_rect_to_screens：合法位置不误判、离屏夹回最近屏、部分出屏、跨屏；
- DialogPlacementFilter：在 Show 事件里按“锚点实际所在屏”显式归位，
  不再信任可能过期的 QWindow.screen() 缓存；双屏环境另做真实过期回归；
- CardDialog 尺寸按父窗目标屏（而非 primaryScreen）夹取；
- MainWindow 恢复位置：靠主屏右缘的合法位置不再被误判出屏。

用法：QT_QPA_PLATFORM=offscreen python tests/test_dialog_placement.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 数据目录隔离：单文件 / discover / pytest 运行方式下都不得读写真实用户数据
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp(prefix="petboard_placement_")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

_qapp = QApplication.instance() or QApplication([])

from app.config import AppConfig
from app.views import dialog_placement as dp
from app.views.card_dialog import CardDialog
from app.views.main_window import MainWindow
from app.views.quick_add_dialog import QuickAddDialog


class _FakeScreen:
    """屏幕替身（测试纯坐标/解析/过滤逻辑用）。"""

    def __init__(self, rect: QRect):
        self._rect = QRect(rect)

    def geometry(self) -> QRect:
        return QRect(self._rect)

    def availableGeometry(self) -> QRect:
        return QRect(self._rect)


class _FakeHandle:
    """QWindow 替身：只暴露 screen()，用于模拟“缓存的屏归属过期”。"""

    def __init__(self, screen):
        self._screen = screen

    def screen(self):
        return self._screen


def _pump(ms: int = 0) -> None:
    """处理挂起事件；ms>0 时等一小会儿（真实窗口映射需要）。"""
    QApplication.processEvents()
    if ms > 0:
        loop_done = {"v": False}
        QTimer.singleShot(ms, lambda: loop_done.__setitem__("v", True))
        while not loop_done["v"]:
            QApplication.processEvents()


class ComputeDialogRectTest(unittest.TestCase):
    """纯几何：弹窗框 = 锚点中心居中 + 夹进目标屏可用区。"""

    def setUp(self):
        self.avail = QRect(1920, 276, 1920, 1032)   # 右侧副屏（本机实测布局）
        self.anchor = QRect(2140, 396, 1080, 640)

    def test_centers_on_anchor_when_room(self):
        size = QSize(460, 691)
        r = dp.compute_dialog_rect(self.anchor, size, self.avail, margin=8)
        self.assertEqual(r.size(), size)
        self.assertLessEqual(abs(r.center().x() - self.anchor.center().x()), 1)
        self.assertLessEqual(abs(r.center().y() - self.anchor.center().y()), 1)
        self.assertTrue(self.avail.contains(r))

    def test_secondary_on_the_left_with_negative_coords(self):
        avail = QRect(-1366, 276, 1366, 768)
        anchor = QRect(-1300, 400, 1080, 640)
        size = QSize(460, 691)
        r = dp.compute_dialog_rect(anchor, size, avail, margin=8)
        self.assertTrue(avail.contains(r))
        self.assertLess(r.left(), 0)   # 必须留在负坐标副屏，不能夹回主屏
        self.assertLessEqual(abs(r.center().x() - anchor.center().x()), 1)

    def test_secondary_above_with_negative_y(self):
        avail = QRect(0, -1080, 1920, 1032)
        anchor = QRect(300, -900, 1080, 640)
        size = QSize(520, 640)
        r = dp.compute_dialog_rect(anchor, size, avail, margin=8)
        self.assertTrue(avail.contains(r))
        self.assertLess(r.top(), 0)

    def test_clamped_when_anchor_near_small_secondary_edge(self):
        avail = QRect(1920, 276, 1366, 768)
        anchor = QRect(3140, 396, 1080, 640)   # 中心已出该屏右缘
        size = QSize(460, 691)
        r = dp.compute_dialog_rect(anchor, size, avail, margin=8)
        self.assertTrue(avail.contains(r))
        self.assertEqual(r.right(), avail.x() + avail.width() - 1 - 8)
        self.assertEqual(r.top(), avail.y() + avail.height() - 691 - 8)

    def test_oversized_dialog_pins_to_available_top_left(self):
        avail = QRect(1920, 276, 1366, 768)
        anchor = QRect(2500, 500, 1080, 640)
        r = dp.compute_dialog_rect(anchor, QSize(2000, 1500), avail, margin=8)
        self.assertEqual(r.topLeft(), QPoint(avail.x() + 8, avail.y() + 8))
        self.assertEqual(r.size(), QSize(2000, 1500))   # 纯函数不强行缩小

    def test_invalid_anchor_centers_in_available(self):
        avail = QRect(1920, 276, 1920, 1032)
        r = dp.compute_dialog_rect(QRect(), QSize(460, 640), avail, margin=8)
        self.assertTrue(avail.contains(r))
        self.assertLessEqual(abs(r.center().x() - avail.center().x()), 1)
        self.assertLessEqual(abs(r.center().y() - avail.center().y()), 1)

    def test_available_with_negative_origin_keeps_margin(self):
        avail = QRect(-1920, -1080, 1920, 1032)
        anchor = QRect(-1900, -1070, 1080, 640)   # 锚点贴左上，弹窗应被夹进可用区
        r = dp.compute_dialog_rect(anchor, QSize(460, 640), avail, margin=8)
        self.assertGreaterEqual(r.left(), avail.x() + 8)
        self.assertGreaterEqual(r.top(), avail.y() + 8)
        self.assertTrue(avail.contains(r))


class FitRectToScreensTest(unittest.TestCase):
    """恢复窗口位置用：按矩形与整屏求交/最近屏夹取。"""

    def setUp(self):
        self.primary = QRect(0, 0, 1920, 1032)

    def test_valid_primary_position_unchanged(self):
        rect = QRect(1767, 20, 132, 132)
        self.assertEqual(dp.fit_rect_to_screens(rect, [self.primary]), rect)

    def test_saved_position_on_unplugged_secondary_clamped_to_primary(self):
        rect = QRect(2046, 296, 132, 132)
        fitted = dp.fit_rect_to_screens(rect, [self.primary])
        self.assertTrue(self.primary.contains(fitted))
        self.assertEqual(fitted.size(), rect.size())
        self.assertEqual(fitted, QRect(1788, 296, 132, 132))

    def test_partially_offscreen_on_secondary_snaps_inside_it(self):
        secondary = QRect(1920, 276, 1920, 1032)
        rect = QRect(3800, 1300, 132, 132)
        fitted = dp.fit_rect_to_screens(rect, [self.primary, secondary])
        self.assertTrue(secondary.contains(fitted))
        self.assertEqual(fitted.topLeft(), QPoint(3708, 1176))

    def test_picks_left_secondary_with_negative_x(self):
        left = QRect(-1366, 276, 1366, 768)
        rect = QRect(-1300, 300, 300, 300)
        self.assertEqual(dp.fit_rect_to_screens(rect, [self.primary, left]), rect)
        far = QRect(-3000, 300, 132, 132)
        fitted = dp.fit_rect_to_screens(far, [self.primary, left])
        self.assertEqual(fitted.x(), -1366)   # 夹进最近的左侧副屏
        self.assertTrue(left.contains(fitted))

    def test_oversized_window_pins_to_screen_origin(self):
        rect = QRect(100, 100, 3000, 2000)
        fitted = dp.fit_rect_to_screens(rect, [self.primary])
        self.assertEqual(fitted.topLeft(), self.primary.topLeft())
        self.assertEqual(fitted.size(), rect.size())

    def test_empty_or_invalid_input(self):
        rect = QRect(10, 10, 100, 100)
        self.assertEqual(dp.fit_rect_to_screens(rect, []), rect)
        self.assertEqual(dp.fit_rect_to_screens(QRect(), [self.primary]), QRect())


class ResolveTargetScreenTest(unittest.TestCase):
    """解析目标屏：先看锚点此刻的实际几何，子控件取顶层窗口。"""

    def test_child_widget_resolves_via_top_level_window(self):
        top = QWidget()
        top.resize(300, 200)
        top.move(40, 30)
        child = QLabel("x", top)
        try:
            expected = QGuiApplication.screenAt(top.frameGeometry().center())
            if expected is not None:
                self.assertIs(dp.resolve_target_screen(child), expected)
        finally:
            top.deleteLater()

    def test_no_anchor_returns_an_existing_screen(self):
        self.assertIn(dp.resolve_target_screen(None), QGuiApplication.screens())

    def test_actual_frame_screen_beats_stale_handle_screen(self):
        """frame 在副屏、windowHandle().screen() 仍是主屏（过期缓存）→ 取副屏。"""
        primary = _FakeScreen(QRect(0, 0, 1920, 1032))
        secondary = _FakeScreen(QRect(1920, 276, 1920, 1032))
        top = QWidget()
        top.resize(1080, 640)
        top.move(2070, 376)
        stale_handle = _FakeHandle(primary)

        def fake_screen_at(pos):
            if secondary.geometry().contains(pos):
                return secondary
            if primary.geometry().contains(pos):
                return primary
            return None

        try:
            # 模拟窗口已显示且句柄缓存的屏是主屏
            with patch.object(dp, "_screens", return_value=[primary, secondary]), \
                 patch.object(dp, "_screen_at", side_effect=fake_screen_at), \
                 patch.object(top, "windowHandle", return_value=stale_handle), \
                 patch.object(top, "isVisible", return_value=True):
                self.assertIs(dp.resolve_target_screen(top), secondary)
        finally:
            top.deleteLater()

    def test_center_in_gap_uses_largest_intersection(self):
        """中心不落在任何屏内（两块屏错位留缝）→ 取与锚点矩形相交面积最大的屏。"""
        primary = _FakeScreen(QRect(0, 0, 1920, 1080))
        secondary = _FakeScreen(QRect(1920, 276, 1920, 1080))
        top = QWidget()
        top.resize(1080, 640)
        top.move(1750, -100)   # 中心 (2289, 219) 在副屏上方的“空区”
        try:
            self.assertFalse(primary.geometry().contains(top.frameGeometry().center()))
            self.assertFalse(secondary.geometry().contains(top.frameGeometry().center()))
            with patch.object(dp, "_screens", return_value=[primary, secondary]), \
                 patch.object(dp, "_screen_at", return_value=None):
                self.assertIs(dp.resolve_target_screen(top), secondary)
        finally:
            top.deleteLater()

    def test_completely_offscreen_uses_cursor_screen_then_primary(self):
        primary = _FakeScreen(QRect(0, 0, 1920, 1032))
        secondary = _FakeScreen(QRect(1920, 276, 1920, 1032))
        top = QWidget()
        top.resize(300, 200)
        top.move(5000, 5000)

        def fake_screen_at(pos):
            return secondary if secondary.geometry().contains(pos) else None

        try:
            # 鼠标在副屏上：取鼠标屏
            with patch.object(dp, "_screens", return_value=[primary, secondary]), \
                 patch.object(dp, "_screen_at", side_effect=fake_screen_at), \
                 patch.object(dp, "_cursor_pos", return_value=QPoint(2500, 500)):
                self.assertIs(dp.resolve_target_screen(top), secondary)
            # 鼠标也不在任何屏内：退回主屏
            with patch.object(dp, "_screens", return_value=[primary, secondary]), \
                 patch.object(dp, "_screen_at", return_value=None), \
                 patch.object(dp, "_cursor_pos", return_value=QPoint(9999, 9999)), \
                 patch.object(dp, "_primary_screen", return_value=primary):
                self.assertIs(dp.resolve_target_screen(top), primary)
        finally:
            top.deleteLater()

    def test_no_screens_returns_none(self):
        with patch.object(dp, "_screens", return_value=[]):
            self.assertIsNone(dp.resolve_target_screen(None))


class FitClientSizeTest(unittest.TestCase):
    """按“窗框”（客户区 + 标题栏等开销）计算应缩到的客户区尺寸。"""

    def test_titlebar_reserved_on_small_secondary(self):
        # 小副屏可用高 728，标题栏 31，两侧 margin 8 → 客户区最多 681
        fitted = dp.fit_client_size_to_available(
            QSize(442, 797), 0, 31, QRect(1920, 276, 1366, 728), margin=8)
        self.assertEqual(fitted, QSize(442, 681))
        self.assertEqual(fitted.height() + 31 + 8 * 2, 728)

    def test_unchanged_when_frame_fits(self):
        fitted = dp.fit_client_size_to_available(
            QSize(442, 797), 0, 31, QRect(1920, 276, 1920, 1032), margin=8)
        self.assertEqual(fitted, QSize(442, 797))

    def test_without_frame_overhead_uses_full_available_minus_margins(self):
        fitted = dp.fit_client_size_to_available(
            QSize(2000, 1500), 0, 0, QRect(0, 0, 500, 500), margin=8)
        self.assertEqual(fitted, QSize(484, 484))


class DialogPlacementFilterTest(unittest.TestCase):
    """Show 事件过滤器：显式归位覆盖 QDialog 的默认居中。"""

    @classmethod
    def setUpClass(cls):
        cls.flt = dp.install_dialog_placement(_qapp)

    def setUp(self):
        self.parent_w = QWidget()
        self.parent_w.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.parent_w.resize(1080, 640)
        self.parent_w.move(80, 40)
        self.parent_w.show()
        _pump(60)

    def tearDown(self):
        self.parent_w.hide()
        self.parent_w.deleteLater()
        _pump(0)

    def test_filter_is_installed_idempotently(self):
        self.assertIsNotNone(self.flt)
        self.assertIs(dp.install_dialog_placement(_qapp), self.flt)

    def test_dialog_is_placed_in_resolved_screen_even_with_parent_elsewhere(self):
        """父窗在主屏，但解析出的目标屏是另一块（用小屏替身模拟）：
        弹窗必须落在解析出的目标屏可用区内，而不是父窗所在的主屏。"""
        fake_avail = QRect(1920, 276, 1366, 768)
        fake = _FakeScreen(fake_avail)
        dlg = QDialog(self.parent_w)
        dlg.resize(400, 300)
        seen = {}

        def _capture():
            seen["frame"] = dlg.frameGeometry()
            dlg.accept()

        QTimer.singleShot(40, _capture)
        with patch.object(dp, "resolve_target_screen", return_value=fake):
            dlg.exec()
        self.assertIn("frame", seen)
        self.assertTrue(fake_avail.contains(seen["frame"]),
                        f"{seen['frame']} 不在目标屏 {fake_avail} 内")
        # 目标屏左上角被可用区夹住（锚点中心在主屏远处）
        self.assertEqual(seen["frame"].topLeft(),
                         QPoint(fake_avail.x() + 8, fake_avail.y() + 8))
        self.assertTrue(dlg.testAttribute(Qt.WA_Moved))

    def test_message_box_also_uses_placement(self):
        fake_avail = QRect(3000, 0, 800, 600)
        fake = _FakeScreen(fake_avail)
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Question, "t", "m", QMessageBox.Yes,
                          self.parent_w)
        seen = {}

        def _capture():
            seen["frame"] = box.frameGeometry()
            box.accept()

        QTimer.singleShot(40, _capture)
        with patch.object(dp, "resolve_target_screen", return_value=fake):
            box.exec()
        self.assertTrue(fake_avail.contains(seen["frame"]))

    def test_card_dialog_frame_fits_small_target_screen(self):
        """小副屏：不仅客户区，最终带标题栏的 frame 也必须完整落在可用区内
        （否则底部「确定/取消」按钮行会落到任务栏或屏幕外）。"""
        fake_avail = QRect(1920, 276, 700, 560)
        fake = _FakeScreen(fake_avail)
        dlg = CardDialog(None, self.parent_w)
        seen = {}

        def _capture():
            seen["frame"] = dlg.frameGeometry()
            dlg.accept()

        QTimer.singleShot(40, _capture)
        with patch.object(dp, "resolve_target_screen", return_value=fake):
            dlg.exec()
        self.assertIn("frame", seen)
        self.assertTrue(fake_avail.contains(seen["frame"]),
                        f"frame {seen['frame']} 超出小副屏可用区 {fake_avail}")
        self.assertGreaterEqual(dlg.width(), AppConfig.CARD_DIALOG_MIN_WIDTH)
        self.assertGreaterEqual(dlg.height(), AppConfig.CARD_DIALOG_MIN_HEIGHT)

    def test_card_dialog_and_quick_add_follow_resolved_screen(self):
        fake_avail = QRect(1920, 276, 1366, 768)
        fake = _FakeScreen(fake_avail)
        for make in (
            lambda: CardDialog(None, self.parent_w),
            lambda: QuickAddDialog("新建卡片", "标题", parent=self.parent_w),
        ):
            dlg = make()
            seen = {}

            def _capture(d=dlg, s=seen):
                s["frame"] = d.frameGeometry()
                d.reject()

            QTimer.singleShot(40, _capture)
            with patch.object(dp, "resolve_target_screen", return_value=fake):
                dlg.exec()
            self.assertTrue(fake_avail.contains(seen["frame"]),
                            f"{type(dlg).__name__}: {seen['frame']} 不在 {fake_avail}")

    def test_cached_nonmodal_dialog_repositions_each_time_it_is_shown(self):
        """设置/归档/日历等复用弹窗：隐藏后主窗换到另一块屏，再次 show()
        必须重新归位（不能停在第一次打开时的旧坐标）。"""
        fake_a = _FakeScreen(QRect(1920, 276, 1366, 768))
        fake_b = _FakeScreen(QRect(-1366, 276, 1366, 768))
        dlg = QDialog(self.parent_w)
        dlg.resize(400, 300)
        with patch.object(dp, "resolve_target_screen", return_value=fake_a):
            dlg.show()
            _pump(60)
            first = dlg.frameGeometry()
            dlg.reject()
            _pump(20)
        self.assertTrue(fake_a.availableGeometry().contains(first), first)
        with patch.object(dp, "resolve_target_screen", return_value=fake_b):
            dlg.show()
            _pump(60)
            second = dlg.frameGeometry()
            dlg.reject()
            _pump(20)
        self.assertTrue(fake_b.availableGeometry().contains(second), second)
        self.assertNotEqual(first, second)

    @unittest.skipUnless(len(QGuiApplication.screens()) >= 2,
                         "需要真实双屏（当前只有一块屏）")
    def test_real_dual_screen_dialog_follows_actual_screen_when_cache_is_stale(self):
        """真实双屏：主窗在 2 号屏上，但 QWindow.screen() 缓存仍指向主屏
        （模拟开机自启时副屏未上线留下的过期状态）→ 弹窗仍必须出现在 2 号屏。"""
        primary = QGuiApplication.primaryScreen()
        secondary = next(s for s in QGuiApplication.screens() if s is not primary)
        geo = secondary.availableGeometry()
        self.parent_w.move(geo.x() + 150, geo.y() + 100)
        _pump(120)
        handle = self.parent_w.windowHandle()
        self.assertIsNotNone(handle)
        handle.setScreen(primary)          # 强制屏幕缓存过期
        _pump(80)
        # 主窗的实际几何仍在 2 号屏
        self.assertIs(QGuiApplication.screenAt(
            self.parent_w.frameGeometry().center()), secondary)

        for make in (
            lambda: CardDialog(None, self.parent_w),
            lambda: QuickAddDialog("新建卡片", "标题", parent=self.parent_w),
        ):
            dlg = make()
            seen = {}

            def _capture(d=dlg, s=seen):
                s["frame"] = d.frameGeometry()
                s["screen"] = QGuiApplication.screenAt(d.frameGeometry().center())
                d.reject()

            QTimer.singleShot(60, _capture)
            dlg.exec()
            self.assertTrue(geo.contains(seen["frame"]))
            self.assertIs(seen["screen"], secondary)


class CardDialogClampTest(unittest.TestCase):
    """保存的尺寸按“父窗目标屏”的可用区夹，而不是 primaryScreen。"""

    def test_clamped_to_target_screen_not_primary(self):
        primary = QGuiApplication.primaryScreen()
        self.assertIsNotNone(primary)
        # 假副屏比主屏小（offscene 默认 800×600 → 假屏 500×500 必然更小）
        fake_avail = QRect(100, 100, 500, 500)
        parent = QWidget()
        try:
            with patch.object(dp, "resolve_target_screen",
                              return_value=_FakeScreen(fake_avail)), \
                 patch.object(AppConfig, "get_card_dialog_size",
                              return_value=QSize(2000, 1500)):
                dlg = CardDialog(None, parent)
            self.assertLessEqual(dlg.width(), 500)
            self.assertLessEqual(dlg.height(), 500)
            self.assertGreaterEqual(dlg.width(), AppConfig.CARD_DIALOG_MIN_WIDTH)
            self.assertGreaterEqual(dlg.height(), AppConfig.CARD_DIALOG_MIN_HEIGHT)
            dlg.deleteLater()
        finally:
            parent.deleteLater()

    def test_without_parent_clamped_to_its_resolved_target_screen(self):
        fake_avail = QRect(100, 100, 500, 500)
        with patch.object(dp, "resolve_target_screen",
                          return_value=_FakeScreen(fake_avail)), \
             patch.object(AppConfig, "get_card_dialog_size",
                          return_value=QSize(2000, 1500)):
            dlg = CardDialog(None)
        self.assertLessEqual(dlg.width(), 500)
        self.assertLessEqual(dlg.height(), 500)
        dlg.deleteLater()


class RestorePositionTest(unittest.TestCase):
    """MainWindow 恢复上次位置：按折叠尺寸判屏，不再误判出屏。"""

    def test_valid_position_near_primary_right_edge_is_restored(self):
        avail = QGuiApplication.primaryScreen().availableGeometry()
        pet_w, pet_h = AppConfig.PET_WIDTH, AppConfig.PET_HEIGHT
        # 贴近主屏右缘：132×132 的桌宠完整可见，但用未布局的 640×480 中心判
        # 会落到屏外（旧实现的 bug）。
        pos = QPoint(avail.x() + avail.width() - pet_w - 5, avail.y() + 5)
        with patch.object(AppConfig, "get_window_pos", return_value=pos):
            w = MainWindow()
        try:
            self.assertEqual(w.pos(), pos)
        finally:
            w.hide()
            w.deleteLater()
            _pump(0)

    def test_offscreen_saved_position_is_clamped_into_a_real_screen(self):
        avail = QGuiApplication.primaryScreen().availableGeometry()
        pet_w, pet_h = AppConfig.PET_WIDTH, AppConfig.PET_HEIGHT
        pos = QPoint(avail.x() + avail.width() + 900, avail.y() + 300)
        with patch.object(AppConfig, "get_window_pos", return_value=pos):
            w = MainWindow()
        try:
            self.assertTrue(any(s.availableGeometry().contains(
                QRect(w.pos(), QSize(pet_w, pet_h)))
                for s in QGuiApplication.screens()))
        finally:
            w.hide()
            w.deleteLater()
            _pump(0)

    def test_invalid_saved_value_returns_false(self):
        with patch.object(AppConfig, "get_window_pos", return_value=None):
            w = MainWindow()
            try:
                self.assertFalse(w._restore_position())
            finally:
                w.hide()
                w.deleteLater()
                _pump(0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
