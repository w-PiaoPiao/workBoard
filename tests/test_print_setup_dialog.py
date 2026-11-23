# -*- coding: utf-8 -*-
"""打印设置对话框与打印输出：皮肤跟随、输出方式、PDF 落盘与校验

覆盖两层：
1. `views.print_setup_dialog.PrintSetupDialog` —— 默认打印机 / 无打印机时
   自动退到 PDF / 输出方式切换 / PDF 路径校验 / 纸张方向份数回传 /
   5 套皮肤 × 明暗重下发样式。
2. `services.print_service` —— QPrinter 配置落地（纸张/方向/份数）、PDF
   真实写出可打开、无打印机与空路径的报错、`print_html` 的取消/确认分支。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

_qapp = QApplication.instance() or QApplication([])

from app.config import AppConfig  # noqa: E402
from app.models.board import Board, BoardList, Card  # noqa: E402
from app.services import print_service  # noqa: E402
from app.services.print_service import PrintOptions  # noqa: E402
from app.views.print_setup_dialog import PrintSetupDialog  # noqa: E402
from app.views.theme import AppTheme  # noqa: E402

_PRINTERS = [("测试打印机", True), ("备用打印机", False)]


class PrintSetupDialogTest(unittest.TestCase):
    """对话框：默认值、退路、校验与回传"""

    def setUp(self):
        self.dlg = PrintSetupDialog("进行中", card_count=6, printers=_PRINTERS)

    def tearDown(self):
        self.dlg.deleteLater()

    def _click_mode(self, mode: str) -> None:
        """走真实点击路径（分段按钮 → changed → _apply_mode）"""
        self.dlg._mode._buttons[mode].click()

    def test_defaults_to_printer_with_default_selected(self):
        self.assertEqual(self.dlg._mode.value(), "printer")
        self.assertEqual(self.dlg._printer_combo.currentData(), "测试打印机")
        self.assertTrue(self.dlg._ok_btn.isEnabled())
        self.assertEqual(self.dlg._ok_btn.text(), "打印")
        opts = self.dlg.options()
        self.assertEqual(opts.target, "printer")
        self.assertEqual(opts.printer_name, "测试打印机")
        self.assertEqual(opts.copies, 1)
        self.assertEqual(opts.paper, "A4")
        self.assertFalse(opts.landscape)

    def test_no_printer_starts_on_pdf_output(self):
        """没有打印机时不能把用户丢进一个"点不动"的界面"""
        dlg = PrintSetupDialog("进行中", printers=[])
        try:
            self.assertEqual(dlg._mode.value(), "pdf")
            self.assertTrue(dlg._ok_btn.isEnabled())
            self.assertEqual(dlg._ok_btn.text(), "导出")
            self.assertFalse(dlg._printer_hint.isHidden())
            self.assertFalse(dlg._printer_box.isVisibleTo(dlg))
            opts = dlg.options()
            self.assertEqual(opts.target, "pdf")
            self.assertTrue(opts.pdf_path.endswith(".pdf"))
        finally:
            dlg.deleteLater()

    def test_switching_to_pdf_prefills_path(self):
        self._click_mode("pdf")
        self.assertEqual(self.dlg._mode.value(), "pdf")
        self.assertEqual(self.dlg._ok_btn.text(), "导出")
        self.assertTrue(self.dlg._pdf_edit.text().endswith(".pdf"))
        self.assertFalse(self.dlg._printer_box.isVisibleTo(self.dlg))
        self.assertFalse(self.dlg._pdf_box.isHidden())

    def test_empty_pdf_path_disables_and_blocks_accept(self):
        self._click_mode("pdf")
        self.dlg._pdf_edit.clear()
        self.assertFalse(self.dlg._ok_btn.isEnabled())
        self.assertIsNone(self.dlg.options())
        self.dlg.accept()
        self.assertEqual(self.dlg.result(), 0)          # 没有被接受
        self.assertFalse(self.dlg._error.isHidden())
        self.assertIn("PDF", self.dlg._error.text())

    def test_options_carry_paper_orientation_copies(self):
        self.dlg._paper.setCurrentIndex(self.dlg._paper.findData("Letter"))
        self.dlg._orientation.setCurrentIndex(
            self.dlg._orientation.findData("landscape"))
        self.dlg._copies.setValue(3)
        opts = self.dlg.options()
        self.assertEqual((opts.paper, opts.landscape, opts.copies),
                         ("Letter", True, 3))
        # 切到 PDF 后这些设置仍要带出去（同一份 options 口径）
        self._click_mode("pdf")
        pdf_opts = self.dlg.options()
        self.assertEqual((pdf_opts.paper, pdf_opts.landscape,
                          pdf_opts.copies), ("Letter", True, 3))
        self.assertEqual(pdf_opts.target, "pdf")

    def test_switching_back_to_printer_restores_label(self):
        self._click_mode("pdf")
        self._click_mode("printer")
        self.assertEqual(self.dlg._ok_btn.text(), "打印")
        self.assertTrue(self.dlg._ok_btn.isEnabled())
        self.assertTrue(self.dlg._pdf_box.isHidden())
        self.assertEqual(self.dlg.options().target, "printer")

    def test_browse_appends_pdf_suffix(self):
        self._click_mode("pdf")
        with patch("app.views.print_setup_dialog.QFileDialog.getSaveFileName",
                   return_value=("/tmp/泳道报告", "")):
            self.dlg._browse_btn.click()
        self.assertEqual(self.dlg._pdf_edit.text(), "/tmp/泳道报告.pdf")
        self.assertTrue(self.dlg._ok_btn.isEnabled())

    def test_browse_cancel_keeps_previous_path(self):
        self._click_mode("pdf")
        before = self.dlg._pdf_edit.text()
        with patch("app.views.print_setup_dialog.QFileDialog.getSaveFileName",
                   return_value=("", "")):
            self.dlg._browse_btn.click()
        self.assertEqual(self.dlg._pdf_edit.text(), before)

    def test_pdf_default_name_sanitizes_lane_title(self):
        dlg = PrintSetupDialog('列/名:带*非法?字符', printers=[])
        try:
            name = Path(dlg.options().pdf_path).name
            for bad in '/\\:*?"<>|':
                self.assertNotIn(bad, name)
            self.assertTrue(name.endswith(".pdf"))
        finally:
            dlg.deleteLater()

    def test_card_count_hint_present(self):
        self.assertFalse(self.dlg._count_hint.isHidden())
        self.assertIn("6", self.dlg._count_hint.text())
        # 没传张数时不显示（避免"共 0 张卡片"这种噪音）
        dlg = PrintSetupDialog("进行中", printers=_PRINTERS)
        try:
            self.assertTrue(dlg._count_hint.isHidden())
        finally:
            dlg.deleteLater()

    def test_reapply_theme_for_every_skin_and_mode(self):
        """5 套皮肤 × 明暗都要能平安重下发（样式表拼错会静默丢样式）"""
        orig_skin = AppTheme.skin()
        orig_mode = AppTheme.mode()
        try:
            for skin in AppConfig.UI_SKINS:
                AppTheme.set_skin(skin, touch_pref=False)
                for mode in ("light", "dark"):
                    AppTheme.set_mode(mode)
                    self.dlg.reapply_theme()   # 不得抛
                    self.assertTrue(self.dlg.styleSheet())
        finally:
            AppTheme.set_skin(orig_skin, touch_pref=False)
            AppTheme.set_mode(orig_mode)


class PrintOutputTest(unittest.TestCase):
    """服务层：QPrinter 配置与真实 PDF 落盘"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp()

    def test_pdf_target_writes_real_pdf(self):
        path = os.path.join(self._tmp, "out.pdf")
        opts = PrintOptions(target="pdf", pdf_path=path, copies=2,
                            paper="Letter", landscape=True)
        html = print_service.build_print_html(
            "泳道", [Card(title="A"), Card(title="B", notes="备注")])
        outcome = print_service.render_to_printer(html, opts)
        self.assertEqual(outcome.target, "pdf")
        self.assertEqual(outcome.path, path)
        with open(path, "rb") as f:
            self.assertEqual(f.read(5), b"%PDF-")
        self.assertGreater(os.path.getsize(path), 500)

    def test_build_printer_applies_paper_orientation_copies(self):
        from PySide6.QtGui import QPageLayout, QPageSize
        opts = PrintOptions(target="pdf", pdf_path="/tmp/x.pdf", copies=3,
                            paper="A5", landscape=True)
        printer = print_service.build_printer(opts)
        self.assertEqual(printer.copyCount(), 3)
        self.assertEqual(printer.pageLayout().pageSize().id(),
                         QPageSize(QPageSize.A5).id())
        self.assertEqual(printer.pageLayout().orientation(),
                         QPageLayout.Landscape)

    def test_pdf_target_without_path_raises(self):
        with self.assertRaises(ValueError) as ctx:
            print_service.build_printer(PrintOptions(target="pdf"))
        self.assertIn("PDF", str(ctx.exception))

    def test_printer_target_without_printers_raises(self):
        """一台打印机都没有时立刻报错，而不是静默打到空设备"""
        with patch.object(print_service, "available_printers",
                          return_value=[]):
            with self.assertRaises(RuntimeError) as ctx:
                print_service.build_printer(PrintOptions(target="printer"))
        self.assertIn("打印机", str(ctx.exception))


class _StubSetupDialog:
    """打印设置对话框替身：记录构造参数，按需返回接受/取消"""

    result: int = QDialog.Accepted
    options_value: PrintOptions | None = None
    seen: list[tuple[str, int]] = []

    def __init__(self, lane_title, card_count=0, parent=None, printers=None):
        type(self).seen.append((lane_title, card_count))

    def exec(self):
        return type(self).result

    def options(self):
        return type(self).options_value

    def deleteLater(self):
        pass


class PrintHtmlFlowTest(unittest.TestCase):
    """print_html：设置对话框的取消/确认分支"""

    _PATCH = "app.views.print_setup_dialog.PrintSetupDialog"

    def setUp(self):
        _StubSetupDialog.result = QDialog.Accepted
        _StubSetupDialog.options_value = PrintOptions(
            target="pdf", pdf_path="/tmp/from-dialog.pdf")
        _StubSetupDialog.seen = []

    def test_cancel_returns_none_and_does_not_render(self):
        _StubSetupDialog.result = QDialog.Rejected
        with patch(self._PATCH, _StubSetupDialog), \
                patch.object(print_service, "render_to_printer") as render:
            self.assertIsNone(print_service.print_html("<html></html>"))
        render.assert_not_called()

    def test_confirm_renders_and_returns_outcome(self):
        with patch(self._PATCH, _StubSetupDialog), \
                patch.object(print_service, "render_to_printer") as render:
            render.return_value = print_service.PrintOutcome(
                target="pdf", path="/tmp/from-dialog.pdf")
            outcome = print_service.print_html(
                "<html></html>", doc_name="进行中", card_count=4)
        render.assert_called_once()
        self.assertEqual(render.call_args[1].get("doc_name"), "进行中")
        self.assertEqual(outcome.target, "pdf")
        self.assertEqual(outcome.path, "/tmp/from-dialog.pdf")
        # 对话框拿到了泳道名与卡片数（提示行要用）
        self.assertEqual(_StubSetupDialog.seen, [("进行中", 4)])


class _FakeStore:
    def __init__(self, board):
        self._board = board

    def load(self):
        return self._board


class _FakeController:
    """只提供 _on_list_print_cards 需要的四个接口"""

    def __init__(self, board):
        self._store = _FakeStore(board)
        self._window = None
        self.notices: list[str] = []
        self.errors: list[str] = []

    def _notify(self, text: str) -> None:
        self.notices.append(text)

    def _show_error(self, text: str) -> None:
        self.errors.append(text)


class PrintPipelineSeamTest(unittest.TestCase):
    """处理器 → 两个对话框 → 真实 QPrinter：参数名漂移类缺陷的护栏

    单测里处理器与 print_html 各自被打桩，`card_count` / `doc_name` 这类
    跨层参数一旦改名，两边都还绿、真机上却直接 TypeError。这里让处理器
    调用真实的 print_html → render_to_printer → QPrinter，只替身两个模态
    对话框（自动化点不动），把接缝真正跑一遍。
    """

    def test_handler_writes_real_pdf_through_pipeline(self):
        from app.controllers.app_controller import AppController

        board = Board.from_dict({})
        lst = BoardList(title="进行中")
        lst.cards = [Card(title="甲"), Card(title="乙", notes="备注")]
        board.lists.append(lst)
        ctrl = _FakeController(board)
        pdf = os.path.join(tempfile.mkdtemp(), "pipeline.pdf")
        opts = PrintOptions(target="pdf", pdf_path=pdf)

        class _Pick:
            def __init__(self, cards, list_title, parent=None):
                self._cards = cards

            def exec(self):
                return QDialog.Accepted

            def selected_ids(self):
                return [c.id for c in self._cards]

            def deleteLater(self):
                pass

        class _Setup(PrintSetupDialog):
            def __init__(self, *args, **kwargs):
                self._opts = opts

            def exec(self):
                return QDialog.Accepted

            def options(self):
                return self._opts

            def deleteLater(self):
                pass

        with patch("app.views.print_dialog.PrintCardsDialog", _Pick), \
                patch("app.views.print_setup_dialog.PrintSetupDialog", _Setup):
            AppController._on_list_print_cards(ctrl, lst.id)

        self.assertEqual(ctrl.errors, [])
        with open(pdf, "rb") as f:
            self.assertEqual(f.read(5), b"%PDF-")
        self.assertTrue(any("pipeline.pdf" in n for n in ctrl.notices),
                        ctrl.notices)


if __name__ == "__main__":
    unittest.main(verbosity=2)
