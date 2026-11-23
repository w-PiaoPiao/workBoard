# -*- coding: utf-8 -*-
"""泳道打印：三列表格 HTML、勾选对话框、菜单信号链路与控制器流程

覆盖四层：
1. `services.print_service.build_print_html` —— 三列内容、空值占位、
   HTML 转义、备注换行保留、日期口径；并用 QTextDocument 解析验证
   "Qt 真能把它渲染成 3 列表格"（否则打印出来是一坨纯文本）。
2. `views.print_dialog.PrintCardsDialog` —— 默认全选、全选/清空、计数、
   结果回传、主题切换。
3. 列头「⋯ → 打印…」→ ListColumn → BoardView 的信号链路。
4. 控制器 `_on_list_print_cards` —— 只打印勾选卡、归档卡不进清单、
   空泳道给提示、取消不打印、打印栈异常转错误提示而不抛出。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QTextDocument, QTextTable  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

_qapp = QApplication.instance() or QApplication([])

from app.models.board import BoardList, Card  # noqa: E402
from app.services import print_service  # noqa: E402
from app.services.print_service import _EMPTY, build_print_html  # noqa: E402
from app.views.board_view import BoardView  # noqa: E402
from app.views.list_column import ListColumn  # noqa: E402
from app.views.list_header import ListHeader  # noqa: E402
from app.views.print_dialog import PrintCardsDialog  # noqa: E402
from app.views.theme import AppTheme  # noqa: E402
from tests import (  # noqa: E402
    capture_notifications,
    restore_notify,
    shared_controller,
)


def _table_of(html: str) -> tuple[QTextDocument, QTextTable]:
    """把打印 HTML 交给 Qt 富文本引擎解析，返回 (文档, 文档里的表格)

    只断言字符串里"看起来有 table"是不够的：打印走 QTextDocument，标签
    一旦不被支持（比如拼错了属性），内容会被静默丢弃。

    文档必须与表格一起返回：表格是文档的子对象，只留 QTextTable 时
    Python 侧文档被回收，C++ 表格随之析构（再取 cell 就是 already deleted）。
    """
    doc = QTextDocument()
    doc.setHtml(html)
    tables = [f for f in doc.rootFrame().childFrames()
              if isinstance(f, QTextTable)]
    assert len(tables) == 1, f"应恰好一张表，实际 {len(tables)}"
    return doc, tables[0]


def _cell_text(table: QTextTable, row: int, col: int) -> str:
    return table.cellAt(row, col).firstCursorPosition().block().text()


class PrintHtmlTest(unittest.TestCase):
    """打印表格的列序、占位、转义与日期口径"""

    def setUp(self):
        self.cards = [
            Card(title="写周报", due_date="2026-11-30", notes="含项目进度"),
            Card(title="整理归档"),
        ]
        self.html = build_print_html(
            "进行中", self.cards, printed_on=date(2026, 11, 23))

    def test_three_columns_with_header_row(self):
        _doc, table = _table_of(self.html)
        self.assertEqual(table.columns(), 3)
        self.assertEqual(table.rows(), len(self.cards) + 1)
        self.assertEqual(
            [_cell_text(table, 0, c) for c in range(3)],
            ["标题", "截止时间", "备注"])

    def test_rows_carry_title_due_and_notes(self):
        _doc, table = _table_of(self.html)
        self.assertEqual(_cell_text(table, 1, 0), "写周报")
        self.assertEqual(_cell_text(table, 1, 1), "2026-11-30")
        self.assertEqual(_cell_text(table, 1, 2), "含项目进度")
        # 未设截止/备注的卡片留占位符，不是空白格
        self.assertEqual(_cell_text(table, 2, 0), "整理归档")
        self.assertEqual(_cell_text(table, 2, 1), _EMPTY)
        self.assertEqual(_cell_text(table, 2, 2), _EMPTY)

    def test_header_line_has_lane_count_and_print_date(self):
        text = QTextDocument()
        text.setHtml(self.html)
        plain = text.toPlainText()
        self.assertIn("进行中", plain)
        self.assertIn("共 2 张", plain)
        self.assertIn("2026-11-23", plain)

    def test_user_data_is_escaped(self):
        """标题/备注是用户与导入数据：`<b>` 必须原样显示，不能当标签渲染"""
        html = build_print_html(
            "列<标题>", [Card(title="<b>不算加粗</b>",
                              notes="A & B <i>斜体?</i>")])
        self.assertIn("&lt;b&gt;不算加粗&lt;/b&gt;", html)
        self.assertIn("A &amp; B", html)
        _doc, table = _table_of(html)
        self.assertEqual(_cell_text(table, 1, 0), "<b>不算加粗</b>")
        self.assertEqual(_cell_text(table, 1, 2), "A & B <i>斜体?</i>")

    def test_notes_keep_line_breaks(self):
        _doc, table = _table_of(build_print_html(
            "待办", [Card(title="多行", notes="第一行\n第二行\n第三行")]))
        cell = table.cellAt(1, 2).firstCursorPosition().block()
        # <br> 在 Qt 里落成段落内换行（U+2028），三行内容都要在
        self.assertIn("第一行", cell.text())
        self.assertIn("第三行", cell.text())
        self.assertIn("\u2028", cell.text())

    def test_non_iso_due_date_printed_verbatim(self):
        """手改数据里的怪日期不丢信息：原样打印，残留中文也不炸"""
        _doc, table = _table_of(build_print_html(
            "待办", [Card(title="怪日期", due_date="下周五")]))
        self.assertEqual(_cell_text(table, 1, 1), "下周五")

    def test_empty_lane_renders_header_only(self):
        """空泳道不抛错（调用方通常已拦掉）：只有表头行"""
        _doc, table = _table_of(build_print_html("空列", []))
        self.assertEqual(table.rows(), 1)
        self.assertEqual(table.columns(), 3)

    def test_html_has_no_unclosed_markup(self):
        """拼串路径最容易漏收尾：解析后的纯文本必须完整（内容不被吞）"""
        html = build_print_html("进行中", self.cards)
        self.assertTrue(html.startswith("<html>"))
        self.assertTrue(html.endswith("</body></html>"))
        self.assertEqual(html.count("<tr>"), html.count("</tr>"))

    def test_english_locale_switches_labels(self):
        """英文界面下三列表头/标题不得露中文（词条 key 写错就静默回退）"""
        from app import i18n

        i18n.set_lang("en")
        try:
            _doc, table = _table_of(build_print_html(
                "In progress", [Card(title="A")]))
            self.assertEqual(
                [_cell_text(table, 0, c) for c in range(3)],
                ["Title", "Due date", "Notes"])
            dlg = PrintCardsDialog([Card(title="A")], "In progress")
            self.assertIn("Print", dlg.windowTitle())
            dlg.deleteLater()
        finally:
            i18n.set_lang("zh")


class PrintCardsDialogTest(unittest.TestCase):
    """勾选对话框：默认全选、快捷按钮、结果回传"""

    def setUp(self):
        self.cards = [Card(title="甲"), Card(title="乙"), Card(title="丙")]
        self.cards[0].due_date = "2026-11-30"
        self.dlg = PrintCardsDialog(self.cards, "进行中")

    def tearDown(self):
        self.dlg.deleteLater()

    def test_defaults_to_all_selected(self):
        """打印是非破坏性动作：默认整列打出来，用户只做减法"""
        self.assertEqual(self.dlg.selected_ids(),
                         [c.id for c in self.cards])
        self.assertTrue(self.dlg._ok_btn.isEnabled())

    def test_clear_all_disables_ok(self):
        self.dlg._none_btn.click()
        self.assertEqual(self.dlg.selected_ids(), [])
        self.assertFalse(self.dlg._ok_btn.isEnabled())
        self.assertFalse(self.dlg._none_btn.isEnabled())
        self.assertTrue(self.dlg._all_btn.isEnabled())

    def test_select_all_restores(self):
        self.dlg._none_btn.click()
        self.dlg._all_btn.click()
        self.assertEqual(self.dlg.selected_ids(),
                         [c.id for c in self.cards])
        self.assertFalse(self.dlg._all_btn.isEnabled())

    def test_partial_selection_count(self):
        self.dlg._none_btn.click()
        self.dlg._boxes[1][0].setChecked(True)
        self.assertEqual(self.dlg.selected_ids(), [self.cards[1].id])
        self.assertIn("1", self.dlg._count_label.text())
        self.assertTrue(self.dlg._ok_btn.isEnabled())

    def test_accept_returns_selected_ids(self):
        self.dlg._none_btn.click()
        self.dlg._boxes[0][0].setChecked(True)
        self.dlg._ok_btn.click()
        self.assertEqual(self.dlg.result(), QDialog.Accepted)
        self.assertEqual(self.dlg.selected_ids(), [self.cards[0].id])

    def test_window_title_names_the_lane(self):
        self.assertIn("进行中", self.dlg.windowTitle())

    def test_tooltip_shows_due_date_only_when_set(self):
        self.assertIn("2026-11-30", self.dlg._boxes[0][0].toolTip())
        self.assertEqual(self.dlg._boxes[1][0].toolTip(), "")

    def test_reapply_theme_does_not_raise(self):
        for mode in ("light", "dark"):
            AppTheme.set_mode(mode)
            self.dlg.reapply_theme()
        AppTheme.set_mode("light")


class PrintMenuWiringTest(unittest.TestCase):
    """列头「⋯ → 打印…」动作与三级信号转发"""

    def test_header_action_emits_list_id(self):
        lst = BoardList(title="待办")
        hdr = ListHeader(lst)
        got: list[str] = []
        hdr.signal_print_cards.connect(got.append)
        hdr._act_print.trigger()
        self.assertEqual(got, [lst.id])
        self.assertEqual(hdr._act_print.text(), "打印…")

    def test_column_forwards_header_signal(self):
        lst = BoardList(title="待办")
        col = ListColumn(lst)
        got: list[str] = []
        col.signal_print_cards.connect(got.append)
        col._header._act_print.trigger()
        self.assertEqual(got, [lst.id])

    def test_board_view_forwards_column_signal(self):
        lst = BoardList(title="待办")
        lst.cards = [Card(title="A")]
        view = BoardView()
        view.refresh([lst])
        got: list[str] = []
        view.signal_list_print_cards.connect(got.append)
        view._columns[0]._header._act_print.trigger()
        self.assertEqual(got, [lst.id])
        view.deleteLater()

    def test_retexts_keeps_print_label(self):
        """语言切换路径会重写菜单文案，别把打印漏掉（漏了英文界面露中文）"""
        hdr = ListHeader(BoardList(title="待办"))
        hdr._act_print.setText("被改了")
        hdr.retexts()
        self.assertEqual(hdr._act_print.text(), "打印…")


_PATCH_DIALOG = "app.views.print_dialog.PrintCardsDialog"


class _StubPrintDialog:
    """打印对话框替身：按 titles 勾选，其余走真实接口签名"""

    stub_picked: list[str] = []
    stub_seen: list[tuple[str, str]] = []   # (cards 标题, 泳道名)
    stub_result: int = QDialog.Accepted

    def __init__(self, cards, list_title, parent=None):
        type(self).stub_seen.append(([c.title for c in cards], list_title))
        picked = {c.id for c in cards if c.title in type(self).stub_picked}
        self._ids = [c.id for c in cards if c.id in picked]

    def exec(self):
        return type(self).stub_result

    def selected_ids(self):
        return list(self._ids)

    def deleteLater(self):
        pass


class ControllerPrintTest(unittest.TestCase):
    """控制器流程：勾选 → 构建 HTML → 打印设置对话框 → 输出"""

    @classmethod
    def setUpClass(cls):
        cls.c = shared_controller()

    def setUp(self):
        self._reset()
        _StubPrintDialog.stub_picked = []
        _StubPrintDialog.stub_seen = []
        _StubPrintDialog.stub_result = QDialog.Accepted
        self.lst = self.c._store.load().lists[0]
        self.lst.title = "打印回归泳道"

    def tearDown(self):
        restore_notify(self.c)
        self._reset()

    def _reset(self):
        board = self.c._store.load()
        for lst in board.lists:
            lst.cards.clear()
        self.c._after_data_change(None)
        self.c._undo_stack.clear()
        self.c._redo_stack.clear()

    def _seed(self) -> tuple[Card, Card, Card]:
        board = self.c._store.load()
        keep = Card(title="要打印的", due_date="2026-11-30", notes="备注甲")
        skip = Card(title="不打印的")
        archived = Card(title="已归档的", archived=True)
        board.lists[0].cards.extend([keep, skip, archived])
        self.c._after_data_change(None)
        return keep, skip, archived

    def test_prints_only_selected_cards_in_three_columns(self):
        keep, skip, _arch = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]

        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html") as pr:
            self.c._on_list_print_cards(self.lst.id)

        pr.assert_called_once()
        html = pr.call_args[0][0]
        self.assertIn("要打印的", html)
        self.assertNotIn("不打印的", html)
        # 三列表头必须齐（用户明确要求的列序）
        self.assertIn("截止时间", html)
        self.assertIn("备注", html)
        # 只读操作：不进撤销栈
        self.assertEqual(self.c._undo_stack, [])

    def test_archived_cards_never_reach_dialog(self):
        _keep, _skip, _arch = self._seed()
        _StubPrintDialog.stub_picked = []
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html"):
            self.c._on_list_print_cards(self.lst.id)
        self.assertEqual(len(_StubPrintDialog.stub_seen), 1)
        titles, lane = _StubPrintDialog.stub_seen[0]
        self.assertNotIn("已归档的", titles)
        self.assertIn("要打印的", titles)
        self.assertEqual(lane, "打印回归泳道")

    def test_empty_lane_notifies_and_skips_dialog(self):
        notes = capture_notifications(self.c)
        with patch(_PATCH_DIALOG) as dlg_cls:
            self.c._on_list_print_cards(self.lst.id)
        dlg_cls.assert_not_called()
        self.assertTrue(any("没有可打印" in n for n in notes), notes)

    def test_cancel_does_not_print(self):
        self._seed()
        _StubPrintDialog.stub_picked = ["要打印的"]
        _StubPrintDialog.stub_result = QDialog.Rejected
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html") as pr:
            self.c._on_list_print_cards(self.lst.id)
        pr.assert_not_called()

    def test_doc_name_is_lane_title(self):
        keep, _s, _a = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html") as pr:
            self.c._on_list_print_cards(self.lst.id)
        self.assertEqual(pr.call_args.kwargs.get("doc_name"), "打印回归泳道")

    def test_print_failure_becomes_error_toast_not_crash(self):
        keep, _s, _a = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html",
                             side_effect=RuntimeError("没有可用打印机")), \
                patch.object(self.c, "_show_error") as err:
            self.c._on_list_print_cards(self.lst.id)   # 不得抛
        err.assert_called_once()
        self.assertIn("打印失败", err.call_args[0][0])

    def test_board_view_signal_is_connected_to_handler(self):
        """接线护栏：_make_column 的转发必须真的连到控制器处理器

        上一条用例直接调处理器，绕过了 AppController 构造期的 connect；
        漏接时界面上点「打印…」毫无反应，而单测全绿。
        """
        keep, _s, _a = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html") as pr:
            self.c._board_view.signal_list_print_cards.emit(self.lst.id)
        pr.assert_called_once()

    def test_pdf_export_notifies_saved_path(self):
        """输出到 PDF 时给一条落盘提示（打印到纸则静默，系统本身有反馈）"""
        keep, _s, _a = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]
        notes = capture_notifications(self.c)
        outcome = print_service.PrintOutcome(
            target="pdf", path="/tmp/泳道清单.pdf")
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html",
                             return_value=outcome):
            self.c._on_list_print_cards(self.lst.id)
        self.assertTrue(any("泳道清单.pdf" in n for n in notes), notes)

    def test_print_setup_cancel_is_silent(self):
        """在打印设置对话框里取消：既不出纸也不弹任何提示"""
        keep, _s, _a = self._seed()
        _StubPrintDialog.stub_picked = [keep.title]
        notes = capture_notifications(self.c)
        with patch(_PATCH_DIALOG, _StubPrintDialog), \
                patch.object(print_service, "print_html", return_value=None):
            self.c._on_list_print_cards(self.lst.id)
        self.assertEqual(notes, [])

    def test_unknown_list_is_noop(self):
        with patch(_PATCH_DIALOG) as dlg_cls:
            self.c._on_list_print_cards("不存在的列表")
        dlg_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
