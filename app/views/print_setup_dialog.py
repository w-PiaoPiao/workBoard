# -*- coding: utf-8 -*-
"""打印设置对话框：应用内自绘，跟随当前视觉皮肤与深浅色

为什么不用系统 QPrintDialog
--------------------------
原生打印面板是系统窗口，**不吃 Qt 样式表**：本应用有 5 套视觉皮肤（荧光绿
终端 / 粗野主义粗描边 / 玻璃拟态…），弹出一块系统灰面板会像"另一个程序"；
应用窗口本身还是常驻置顶的无边框窗口，原生面板的层级与焦点行为也不可控。
所以把「打印机 / 份数 / 纸张 / 方向 / 输出到 PDF」收进应用内对话框，确认后
由 `services.print_service` 直接驱动 QPrinter 输出。

替代掉的原生能力
----------------
- 「另存为 PDF」→「PDF 文件」分段按钮 + 路径选择（默认桌面，文件名取泳道名，
  可选另存位置）；输出方式用分段按钮而不是复选框，是因为它决定主按钮语义
  （打印 / 导出），两个并列选项比"勾了才变"的复选框更不容易误读。
- 页面范围 / 逐页预览 → 不需要：一次只打印勾选出来的几十张卡片，纸张与
  方向已够用。
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.i18n import tr
from app.services.print_service import (
    PAPER_NAMES,
    PrintOptions,
    available_printers,
    default_printer_name,
)
from app.views import tokens
from app.views.controls import ComboBox, SegmentedControl, SpinBox
from app.views.quick_add_dialog import _input_dialog_style
from app.views.theme import AppTheme, primary_button_style

_MODE_PRINTER = "printer"
_MODE_PDF = "pdf"

_ORIENT_PORTRAIT = "portrait"
_ORIENT_LANDSCAPE = "landscape"

# 泳道名清洗后的兜底文件名（纯 ASCII：避免把标题里的全角标点带进路径）
_PDF_FALLBACK_NAME = "print"


def _safe_filename(name: str) -> str:
    """标题 → 可用文件名：路径分隔符等替换成下划线，空标题给兜底名"""
    cleaned = "".join(
        "_" if ch in '\\/:*?"<>|' else ch for ch in name).strip()
    return cleaned[:60] or _PDF_FALLBACK_NAME


def _default_pdf_path(lane_title: str) -> str:
    """默认 PDF 路径：桌面 / 泳道名_日期.pdf（桌面不可用退回家目录/临时目录）"""
    folder = (QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
              or QStandardPaths.writableLocation(
                  QStandardPaths.HomeLocation)
              or tempfile.gettempdir())
    name = f"{_safe_filename(lane_title)}_{date.today():%Y%m%d}.pdf"
    return str(Path(folder) / name)


class PrintSetupDialog(QDialog):
    """打印设置：输出方式 / 打印机 / 纸张 / 方向 / 份数 / PDF 路径

    printers 仅供测试注入 [(打印机名, 是否默认), ...]；生产路径传 None 时
    向系统查询（没有打印系统也不会抛错，会自动退到 PDF 输出）。
    """

    def __init__(self, lane_title: str, card_count: int = 0, parent=None,
                 printers: list[tuple[str, bool]] | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("打印设置"))
        self.setModal(True)
        self.setMinimumWidth(440)
        self._lane_title = lane_title
        self._default_pdf_path = _default_pdf_path(lane_title)
        self._printers = (list(printers) if printers is not None
                          else available_printers())
        if printers is None:
            self._default_printer = default_printer_name()
        else:
            self._default_printer = next(
                (name for name, is_default in self._printers
                 if is_default), "")

        root = QVBoxLayout(self)
        root.setContentsMargins(*tokens.dialog_margins(bottom_trim=2))
        root.setSpacing(8)

        self._count_hint = QLabel(
            tr("共 {n} 张卡片").format(n=card_count))
        self._count_hint.setObjectName("bulkHint")
        self._count_hint.setVisible(card_count > 0)
        root.addWidget(self._count_hint)

        # ── 输出方式 ──────────────────────────────────────
        cap_mode = QLabel(tr("输出方式"))
        cap_mode.setProperty("cap", True)
        root.addWidget(cap_mode)
        self._mode = SegmentedControl(
            [(_MODE_PRINTER, tr("打印机")), (_MODE_PDF, tr("PDF 文件"))])
        cap_mode.setBuddy(self._mode)
        self._mode.setAccessibleName(tr("输出方式"))
        self._mode.changed.connect(self._apply_mode)
        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.addWidget(self._mode, 0)
        mode_row.addStretch(1)
        root.addLayout(mode_row)

        # 没有打印机时把原因放在最外层：跟着打印机区一起隐藏的话，用户
        # 只会看到一个"被切换成 PDF"的界面而不知道发生了什么
        self._printer_hint = QLabel(tr("未找到可用打印机，将以 PDF 文件输出"))
        self._printer_hint.setObjectName("bulkHint")
        self._printer_hint.setWordWrap(True)
        self._printer_hint.setVisible(not self._printers)
        root.addWidget(self._printer_hint)

        # ── 打印机（PDF 输出时整块隐藏）────────────────────
        self._printer_box = QWidget(self)
        pbox = QVBoxLayout(self._printer_box)
        pbox.setContentsMargins(0, 0, 0, 0)
        pbox.setSpacing(4)
        cap_printer = QLabel(tr("打印机"))
        cap_printer.setProperty("cap", True)
        pbox.addWidget(cap_printer)
        self._printer_combo = ComboBox()
        cap_printer.setBuddy(self._printer_combo)
        self._printer_combo.setAccessibleName(tr("打印机"))
        for name, _is_default in self._printers:
            self._printer_combo.addItem(name, name)
        self._printer_combo.setCurrentIndex(self._default_index())
        self._printer_combo.setEnabled(bool(self._printers))
        self._printer_combo.currentIndexChanged.connect(
            lambda _i: self._update_state())
        pbox.addWidget(self._printer_combo)
        root.addWidget(self._printer_box)

        # ── PDF 路径（打印机输出时整块隐藏）────────────────
        self._pdf_box = QWidget(self)
        pdf_box_lay = QVBoxLayout(self._pdf_box)
        pdf_box_lay.setContentsMargins(0, 0, 0, 0)
        pdf_box_lay.setSpacing(4)
        cap_pdf = QLabel(tr("PDF 保存位置"))
        cap_pdf.setProperty("cap", True)
        pdf_box_lay.addWidget(cap_pdf)
        pdf_row = QHBoxLayout()
        pdf_row.setContentsMargins(0, 0, 0, 0)
        pdf_row.setSpacing(6)
        self._pdf_edit = QLineEdit()
        self._pdf_edit.setAccessibleName(tr("PDF 保存位置"))
        self._pdf_edit.textChanged.connect(self._update_state)
        pdf_row.addWidget(self._pdf_edit, 1)
        self._browse_btn = QPushButton(tr("浏览…"))
        self._browse_btn.setCursor(Qt.PointingHandCursor)
        self._browse_btn.setAutoDefault(False)
        self._browse_btn.clicked.connect(self._browse_pdf)
        cap_pdf.setBuddy(self._pdf_edit)
        pdf_row.addWidget(self._browse_btn)
        pdf_box_lay.addLayout(pdf_row)
        root.addWidget(self._pdf_box)

        # ── 纸张 / 方向 / 份数 ────────────────────────────
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        caps = (tr("纸张"), tr("方向"), tr("份数"))
        self._paper = ComboBox()
        self._paper.setAccessibleName(tr("纸张"))
        for name in PAPER_NAMES:
            self._paper.addItem(name, name)
        self._orientation = ComboBox()
        self._orientation.setAccessibleName(tr("方向"))
        self._orientation.addItem(tr("纵向"), _ORIENT_PORTRAIT)
        self._orientation.addItem(tr("横向"), _ORIENT_LANDSCAPE)
        self._copies = SpinBox()
        self._copies.setAccessibleName(tr("份数"))
        self._copies.setRange(1, 99)
        self._copies.setValue(1)
        for col, (label, widget) in enumerate(zip(
                caps, (self._paper, self._orientation, self._copies))):
            cap = QLabel(label)
            cap.setProperty("cap", True)
            cap.setBuddy(widget)
            grid.addWidget(cap, 0, col)
            grid.addWidget(widget, 1, col)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 0)
        self._copies.setMaximumWidth(tokens.space(72))
        root.addLayout(grid)

        # ── 错误提示（不弹 QMessageBox：模态套模态，且原生框不吃皮肤）──
        self._error = QLabel()
        self._error.setObjectName("inputError")
        self._error.setWordWrap(True)
        self._error.setVisible(False)
        root.addWidget(self._error)

        # ── 按钮 ──────────────────────────────────────────
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self._ok_btn = QPushButton(tr("打印"))
        self._ok_btn.setDefault(True)
        self._ok_btn.setCursor(Qt.PointingHandCursor)
        self._ok_btn.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(self._ok_btn)
        root.addLayout(btns)

        # 没有打印机时直接落在 PDF 输出：不把用户丢进一个"点不动"的界面。
        # 先 set_value（静音落位）再 _apply_mode：_update_state 读的是 .value()，
        # 顺序反了会把主按钮初态算错（无打印机时按钮应可用）
        initial = _MODE_PRINTER if self._printers else _MODE_PDF
        self._mode.set_value(initial)
        self._apply_mode(initial)
        self.reapply_theme()
        # D-4/D-10：注册主题回调（切皮肤/深浅色时重下发本对话框样式）
        from app.views.theme import register_dialog
        register_dialog(self)

    # ── 状态同步 ──────────────────────────────────────────

    def _default_index(self) -> int:
        """默认打印机在列表中的下标（找不到就选第一台）"""
        for i, (name, _is_default) in enumerate(self._printers):
            if name == self._default_printer:
                return i
        return 0

    def _apply_mode(self, mode: str) -> None:
        """切换输出方式：打印机 / PDF 各自显隐，主按钮文案跟着变"""
        to_pdf = mode == _MODE_PDF
        self._printer_box.setVisible(not to_pdf)
        self._pdf_box.setVisible(to_pdf)
        self._ok_btn.setText(tr("导出") if to_pdf else tr("打印"))
        if to_pdf and not self._pdf_edit.text().strip():
            self._pdf_edit.setText(self._default_pdf_path)
        self._set_error("")
        self._update_state()

    def _update_state(self) -> None:
        to_pdf = self._mode.value() == _MODE_PDF
        if to_pdf:
            ready = bool(self._pdf_edit.text().strip())
        else:
            ready = bool(self._printers)
        self._ok_btn.setEnabled(ready)

    def _set_error(self, text: str) -> None:
        self._error.setText(text)
        self._error.setVisible(bool(text))

    def _browse_pdf(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(
            self, tr("选择 PDF 保存位置"),
            self._pdf_edit.text().strip(), tr("PDF 文件 (*.pdf)"))
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        self._pdf_edit.setText(path)
        self._set_error("")
        self._update_state()

    # ── 结果 ──────────────────────────────────────────────

    def options(self) -> PrintOptions | None:
        """收集的打印意图；必填项缺失（无 PDF 路径 / 无打印机）返回 None"""
        to_pdf = self._mode.value() == _MODE_PDF
        copies = self._copies.value()
        paper = self._paper.currentData() or "A4"
        landscape = self._orientation.currentData() == _ORIENT_LANDSCAPE
        if to_pdf:
            path = self._pdf_edit.text().strip()
            if not path:
                return None
            return PrintOptions(target=_MODE_PDF, pdf_path=path,
                                copies=copies, paper=paper,
                                landscape=landscape)
        if not self._printers:
            return None
        return PrintOptions(
            target=_MODE_PRINTER,
            printer_name=self._printer_combo.currentData() or "",
            copies=copies, paper=paper, landscape=landscape)

    def accept(self) -> None:
        """校验失败时留在对话框里解释原因，不静默关闭"""
        if self.options() is None:
            if self._mode.value() == _MODE_PDF:
                self._set_error(tr("请先选择 PDF 保存位置"))
                self._pdf_edit.setFocus()
            else:
                self._set_error(tr("没有可用的打印机"))
            return
        super().accept()

    # ── 主题 / 皮肤 ───────────────────────────────────────

    def reapply_theme(self) -> None:
        c = AppTheme.colors()
        self.setStyleSheet(
            _input_dialog_style(c)
            + f"""
            QPushButton#segmentBtn {{
                background: transparent;
                color: {c['text_secondary']};
                border: none;
                border-radius: {tokens.radius('pill')}px;
                {tokens.pad_preset(AppConfig.UI_PAD_PILL)};
                {tokens.font_css(12)};
            }}
            QPushButton#segmentBtn:hover {{ color: {c['text_primary']}; }}
            QPushButton#segmentBtn:checked {{
                background: transparent;
                color: {c['accent']};
                font-weight: bold;
                border-color: transparent;
            }}
            QPushButton#segmentBtn:focus {{
                border: {tokens.FOCUS_RING_WIDTH}px solid {c['focus_ring']};
            }}
            """)
        # 主按钮单独下发（accent 实心 + accent_on 文字，与其它对话框同源）
        self._ok_btn.setStyleSheet(primary_button_style(c))
        # 分段按钮的高亮块是自绘的（取 AppTheme 实时色），只需重绘
        self._mode.reapply_theme()
        # 纸张/方向/份数的高度随皮肤造型（brutal 的粗描边会撑高控件）
        for w in (self._paper, self._orientation, self._copies,
                  self._printer_combo, self._pdf_edit, self._browse_btn):
            w.updateGeometry()

