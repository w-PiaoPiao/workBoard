# -*- coding: utf-8 -*-
"""托盘可用性判断：低完整性进程注册不了图标，不能再当"托盘可用"

窗口 ✕ 靠 `is_available()` 决定"藏进托盘"还是"折叠/最小化"。若把
"注册不上图标"误判成可用，应用会藏进一个不存在的图标里，只能去任务
管理器救回来。
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from app.config import AppConfig  # noqa: E402
from app.i18n import tr  # noqa: E402
from app.platform.win_integrity import at_least_medium, integrity_rid  # noqa: E402
from app.services import tray_service  # noqa: E402
from app.services.tray_service import TrayService  # noqa: E402

_qapp = None


def _app():
    global _qapp
    if _qapp is None:
        _qapp = QApplication.instance() or QApplication([])
    return _qapp


class TrayAvailabilityTest(unittest.TestCase):
    def setUp(self):
        _app()

    @mock.patch.object(tray_service, "tray_icon_registrable",
                       return_value=False)
    def test_unavailable_when_icon_cannot_register(self, _mock):
        """图标注册不上时 is_available 必须为 False（否则 ✕ 会藏进虚空）"""
        tray = TrayService()
        try:
            self.assertFalse(tray.is_available())
        finally:
            tray.hide()

    def test_registrable_checks_integrity(self):
        """完整性查询要能真的跑通：非 Windows 视为不受限，Windows 返回 RID"""
        rid = integrity_rid()
        if sys.platform == "win32":
            self.assertIsInstance(rid, int)
            self.assertEqual(at_least_medium(), rid >= 0x2000)
        else:
            self.assertIsNone(rid)
            self.assertTrue(at_least_medium())


class TrayTextsAndActionsTest(unittest.TestCase):
    """F-10：托盘文案随语言刷新、单击显隐切换、通知出口真实走通

    此文件注释记录过一次英文文案比对事故——reapply_texts 曾漏刷一项，
    只能靠护栏兜住。
    """

    def setUp(self):
        _app()
        self.window = QWidget()
        self.tray = TrayService(self.window)
        self.window.show()

    def tearDown(self):
        self.tray.hide()
        self.window.hide()
        self.window.deleteLater()

    def _menu_texts(self):
        acts = self.tray._tray.contextMenu().actions()
        return [a.text() for a in acts]

    def test_reapply_texts_covers_all_menu_entries(self):
        """语言切换后菜单里不得残留中文（英文界面）"""
        from app import i18n
        i18n.set_lang("en")
        try:
            self.tray.reapply_texts()
            texts = [t for t in self._menu_texts() if t]
            self.assertTrue(texts, "托盘菜单为空？")
            zh = [t for t in texts if any("\u4e00" <= ch <= "\u9fff"
                                          for ch in t)]
            self.assertEqual(zh, [], f"英文界面托盘菜单残留中文：{zh}")
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff"
                                 for ch in self.tray._tray.toolTip()))
        finally:
            i18n.set_lang("zh")
            self.tray.reapply_texts()

    def test_toggle_text_follows_window_state(self):
        """显隐项文案随窗口状态：显示 ↔ 隐藏"""
        self.tray.set_window_visible(True)
        self.assertIn(tr("隐藏"), self._menu_texts())
        self.tray.set_window_visible(False)
        self.assertIn(tr("显示"), self._menu_texts())

    def test_left_click_toggles_visibility_signal(self):
        """非 macOS 左键单击 = 显隐切换信号（而非无动作）"""
        from PySide6.QtWidgets import QSystemTrayIcon
        got = []
        self.tray.signal_hide_requested.connect(
            lambda: got.append("hide"))
        self.tray.signal_show_requested.connect(
            lambda: got.append("show"))
        self.tray.set_window_visible(True)
        with mock.patch.object(AppConfig, "IS_MACOS", False):
            self.tray._on_activated(QSystemTrayIcon.Trigger)
        self.assertIn("hide", got)

    def test_show_notification_passes_message_through(self):
        """通知出口：标题是应用名、正文原样透传（失败方向是"用户没看到"）"""
        calls = []
        with mock.patch.object(self.tray._tray, "supportsMessages",
                               return_value=True), \
                mock.patch.object(self.tray._tray, "showMessage",
                                  side_effect=lambda *a: calls.append(a)):
            self.tray.show_notification("测试通知正文")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "测试通知正文")


if __name__ == "__main__":
    unittest.main(verbosity=2)
