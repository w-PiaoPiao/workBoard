# -*- coding: utf-8 -*-
"""打印泳道对话框：勾选要打印的卡片，确认后进应用内打印设置

设计取舍：**默认全选**——打印不改变任何数据，用户通常是"整列打出来给
人看"，再从里面取消掉不需要的几张；与批量归档对话框"默认全不选"正好相
反，那里是删除动作，不能替用户做决定。

对话框只负责收集意图（勾了哪几张），打印设置、表格布局与输出由
`app.services.print_service` 承担；与批量归档/批量编辑的结果回传范式一致。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.i18n import tr
from app.models.board import Card
from app.views import tokens
from app.views.quick_add_dialog import _input_dialog_style
from app.views.theme import AppTheme, primary_button_style


class PrintCardsDialog(QDialog):
    """泳道打印：逐张勾选后交给打印服务"""

    def __init__(self, cards: list[Card], list_title: str, parent=None):
        super().__init__(parent)
        # 标题带泳道名：同一时刻可能开着多个看板列，打印前要能确认打的是哪列
        self.setWindowTitle(tr("打印「{title}」").format(title=list_title))
        self.setModal(True)
        self.setMinimumSize(460, 400)
        self._boxes: list[tuple[QCheckBox, str]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(*tokens.dialog_margins(bottom_trim=2))
        root.setSpacing(8)

        hint = QLabel(tr("勾选要打印的卡片，打印内容含标题 / 截止时间 / 备注"))
        hint.setObjectName("bulkHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        host.setObjectName("printHost")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(4)
        for card in cards:
            box = QCheckBox(card.title)
            box.setChecked(True)      # 默认全选：打印是非破坏性动作
            box.setCursor(Qt.PointingHandCursor)
            box.setAccessibleName(
                tr("打印 {title}").format(title=card.title))
            due = (card.due_date or "").strip()
            if due:
                box.setToolTip(tr("{title}\n截止日期 {date}").format(
                    title=card.title, date=due))
            box.toggled.connect(self._update_state)
            self._boxes.append((box, card.id))
            lay.addWidget(box)
        lay.addStretch(1)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        # 快捷选择 + 计数
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self._all_btn = QPushButton(tr("全选"))
        self._all_btn.setObjectName("bulkToolBtn")
        self._all_btn.setCursor(Qt.PointingHandCursor)
        self._all_btn.clicked.connect(lambda: self._set_all(True))
        self._none_btn = QPushButton(tr("清空选择"))
        self._none_btn.setObjectName("bulkToolBtn")
        self._none_btn.setCursor(Qt.PointingHandCursor)
        self._none_btn.clicked.connect(lambda: self._set_all(False))
        tools.addWidget(self._all_btn)
        tools.addWidget(self._none_btn)
        tools.addStretch(1)
        self._count_label = QLabel()
        self._count_label.setObjectName("bulkCount")
        tools.addWidget(self._count_label)
        root.addLayout(tools)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        self._ok_btn = QPushButton(tr("打印"))
        self._ok_btn.setDefault(True)
        self._ok_btn.setCursor(Qt.PointingHandCursor)
        self._ok_btn.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(self._ok_btn)
        root.addLayout(btns)

        self._update_state()
        self.reapply_theme()
        # D-4：注册主题回调（batch_archive_dialog 同款注释）
        from app.views.theme import register_dialog
        register_dialog(self)

    # ── 交互 ──────────────────────────────────────────────

    def _set_all(self, checked: bool) -> None:
        """全选/清空：只翻状态，逐项 toggled 会累积刷新计数（可接受）"""
        for box, _cid in self._boxes:
            box.setChecked(checked)

    def _update_state(self) -> None:
        n = len(self.selected_ids())
        self._count_label.setText(tr("已选 {n} 张").format(n=n))
        self._ok_btn.setEnabled(n > 0)
        self._all_btn.setEnabled(n < len(self._boxes))
        self._none_btn.setEnabled(n > 0)

    # ── 结果 ──────────────────────────────────────────────

    def selected_ids(self) -> list[str]:
        """勾选的卡片 id（按列内顺序，不是勾选先后）"""
        return [cid for box, cid in self._boxes if box.isChecked()]

    # ── 主题 ──────────────────────────────────────────────

    def reapply_theme(self) -> None:
        c = AppTheme.colors()
        # 滚动区与勾选行必须显式透明：QScrollArea 默认画白底，深色主题下
        # 会露出整块白板（同日历/归档对话框的处理）
        self.setStyleSheet(
            _input_dialog_style(c)
            + f"""
            QScrollArea, QScrollArea > QWidget > QWidget {{
                background: transparent;
                border: none;
            }}
            QWidget#printHost {{ background: transparent; }}
            QCheckBox {{
                color: {c['text_primary']};
                {tokens.font_css(12)};
                {tokens.pad(5, 4)};
            }}
            QCheckBox:hover {{ color: {c['accent']}; }}
            """)
        self._ok_btn.setStyleSheet(primary_button_style(c))
