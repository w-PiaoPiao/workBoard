# -*- coding: utf-8 -*-
"""拆分模块漏导入回归护栏（v1.0.6 重构批次的事故复盘）

背景：1.0.6 把 `board_view.py` / `app_controller.py` 按职责拆成多个小模块时，
若干名字跟着代码一起搬走了、对应的 `import` 却没跟着搬。这类缺陷有个共同
特征——**平时不触发，走到对应路径才 NameError**：

- 在 Qt 槽函数里异常会被吞掉，表现是「按钮点了没反应」；
- 在启动路径上则被 main.py 兜底成「应用启动失败」弹窗（用户实测到的那条）。

本文件逐条钉住 7 条已复现的路径（修复前每条都抛 NameError）：

A 启动时「暂停动画」偏好为关（settings_bridge 漏 `motion`）
B 按 ? 打开快捷键面板（dialog_coordinator 漏 `QApplication` / `Qt`）
C 设置里切换界面密度（settings_bridge 漏 `Qt`）
D 列头「⋯」菜单（list_header 漏 `QPoint`）
E 长列整列拖拽的拖影限高分支（board_common 漏 `QRect` 与主题色辅助）
F 日历空白格双击建卡（dialog_coordinator 漏 `QDialog`）
G 皮肤回退分支（tokens 的 `getter` 变量丢失）
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QWidget,
)

_qapp = QApplication.instance() or QApplication([])

from app.config import AppConfig  # noqa: E402
from app.controllers.app_controller import AppController  # noqa: E402
from app.models.board import BoardList  # noqa: E402
from app.views import motion  # noqa: E402
from app.views.theme import AppTheme  # noqa: E402


class SplitModuleImportTest(unittest.TestCase):
    """重构拆分模块后漏 import 的 7 条路径"""

    @classmethod
    def setUpClass(cls):
        from tests import shared_controller
        cls.c = shared_controller()

    def setUp(self):
        board = self.c._store.load()
        for lst in board.lists:
            lst.cards.clear()
        if not board.lists:
            board.lists.append(BoardList(title="待办"))
        self.c._after_data_change(None)
        self.c._undo_stack.clear()
        self.c._redo_stack.clear()

    def _list(self):
        return self.c._store.load().lists[0]

    # ── A. 启动路径（用户实测的崩溃点）────────────────────

    def test_startup_with_animation_pref_off(self):
        """「暂停动画」偏好为关时启动：控制器构造不得抛 NameError

        启动时 `AppController.__init__` 会恢复该偏好并调
        `_on_pet_animation_toggled(False)`；settings_bridge 拆分时漏了
        `motion` 的 import，导致这条路径直接 NameError，main.py 兜底弹
        「应用启动失败：NameError: name 'motion' is not defined」。默认
        动画偏好为开，所以常规启动与 CI 全量都碰不到——只有关过动画的
        老用户升级后必崩。
        """
        AppConfig.save_animation_enabled(False)
        try:
            c = AppController()
            self.assertFalse(motion.enabled())
            c._window.hide()
            c._window.deleteLater()
        finally:
            AppConfig.save_animation_enabled(True)
            motion.set_enabled(True)   # 全局动效开关，别泄给后续用例

    # ── B. 快捷键面板 ────────────────────────────────────

    def test_shortcuts_dialog_path(self):
        """按 ? 打开快捷键面板：依赖 QApplication / Qt 两个名字

        dialog_coordinator 拆分后两者都没导入；属 Qt 槽函数路径，异常被
        吞掉后表现为「按 ? 没反应」。
        """
        from app.views import shortcuts_dialog

        with patch("app.controllers.dialog_coordinator.QApplication") as qapp, \
                patch.object(shortcuts_dialog, "ShortcutsDialog") as dlg_cls:
            qapp.focusWidget.return_value = None
            qapp.activeModalWidget.return_value = None
            self.c._on_shortcuts_open()
        dlg_cls.assert_called_once()

    # ── C. 界面密度切换 ──────────────────────────────────

    def test_ui_scale_switch_path(self):
        """切换界面密度：等待光标那行依赖 `Qt`

        settings_bridge 拆分后 `Qt` 没导入，且该异常发生在「先落盘、再
        重下 QSS」之间——偏好已写、界面没换，用户看到的是「切了没反应，
        重启才生效」。
        """
        orig = AppConfig.get_ui_scale()
        target = "compact" if orig != "compact" else "standard"
        try:
            with patch.object(AppTheme, "apply"), \
                    patch.object(QApplication, "setOverrideCursor"), \
                    patch.object(QApplication, "restoreOverrideCursor"):
                self.c._on_ui_scale_selected(target)
                QApplication.processEvents()   # 跑掉 singleShot 的重下样式
            self.assertEqual(AppConfig.get_ui_scale(), target)
        finally:
            AppConfig.save_ui_scale(orig)

    # ── D. 列头「⋯」菜单 ─────────────────────────────────

    def test_list_header_menu_path(self):
        """列头「⋯」菜单：定位点用 QPoint，list_header 没导入

        菜单是重命名/删除/资金监视/批量归档的唯一入口，NameError 会让
        「⋯」按钮彻底失效。
        """
        from app.views import list_header

        hdr = list_header.ListHeader(BoardList(title="列头菜单回归"))
        with patch.object(list_header, "_popup_menu", return_value=None) as pm:
            hdr._show_menu()
        pm.assert_called_once()
        pos = pm.call_args[0][1]
        self.assertIsInstance(pos, QPoint)

    # ── E. 长列整列拖拽 ──────────────────────────────────

    def test_long_column_drag_ghost_path(self):
        """长列整列拖拽的拖影限高分支：QRect / 主题色辅助都要能解析

        列高超过 LIST_DRAG_GHOST_MAX_H 时才会走进这条分支——短列测试
        （与手点）都碰不到，一旦在原生拖拽循环里抛 NameError 还会打断
        整个拖放会话。
        """
        from app.views import board_common

        src = QWidget()
        src.grab = lambda: QPixmap(320, 900)   # 模拟超长列截图
        with patch.object(board_common, "QDrag") as drag_cls:
            board_common._begin_list_drag(src, BoardList(title="长列"))
        ghost = drag_cls.return_value.setPixmap.call_args[0][0]
        self.assertEqual(ghost.height(), AppConfig.LIST_DRAG_GHOST_MAX_H)
        self.assertEqual(ghost.width(), 320)

    # ── F. 日历空白格建卡 ────────────────────────────────

    def test_calendar_blank_create_path(self):
        """日历里双击空白格新建卡片：结果判定依赖 `QDialog.Accepted`"""
        from app.views import quick_add_dialog

        fake = MagicMock()
        fake.return_value.exec.return_value = QDialog.Accepted
        fake.return_value.text.return_value = "日历双击建卡"
        try:
            with patch.object(quick_add_dialog, "QuickAddDialog", fake):
                self.c._on_calendar_create("2026-12-01")
            cards = self._list().cards
            self.assertEqual(cards[0].title, "日历双击建卡")
            self.assertEqual(cards[0].due_date, "2026-12-01")
        finally:
            self.c._on_undo_requested(False)   # 回滚插入，别污染后续用例

    # ── G. 皮肤回退分支 ──────────────────────────────────

    def test_skin_fallback_path(self):
        """AppTheme 未就绪时的皮肤回退：`getter` 丢弃后该分支 NameError

        阶段 6 把 `getter = getattr(AppConfig, "get_ui_skin", None)` 改成了
        未使用的 `value = ...`，但 return 仍引用 getter。主题已就绪时
        走不到这里，只有在早期导入/测试环境才触发。
        """
        from app.views import theme, tokens

        with patch.object(theme.AppTheme, "skin",
                          side_effect=RuntimeError("主题未就绪")):
            self.assertEqual(tokens._current_skin(),
                             AppConfig.get_ui_skin())


if __name__ == "__main__":
    unittest.main(verbosity=2)
