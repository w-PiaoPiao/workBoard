# -*- coding: utf-8 -*-
"""列头控件与列表重命名（自 board_view.py 纯移动拆出，A-4/4.1）

_TileLabel（双击改名入口）/ ListHeader（列名、计数徽章、批量归档入口、
折叠按钮）/ _RenameEdit 与 _ACTIVE_RENAME 全局编辑器状态。板级样式表
仍是整块设置（#listTitle 等选择器在 _board_qss 里），本模块不自带 QSS。
"""

import shiboken6
from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.i18n import tr
from app.models.board import BoardList
from app.views.board_common import _begin_list_drag, _popup_menu, _set_prop
from app.views.card_widget import CardWidget, _is_done_list


def _ListColumn():
    """ListColumn 运行时取类（第⑤步拆到 list_column；模块级 import 成环）"""
    from app.views.board_view import ListColumn
    return ListColumn
from app.views.card_widget import CardWidget


class _TitleLabel(QLabel):
    """列表标题标签：双击进入重命名（子类覆写，替代实例 monkeypatch）"""

    def __init__(self, text: str, header: "ListHeader", parent=None):
        super().__init__(text, parent)
        # 列名同样可含 "<"（导入直通）：按纯文本渲染（E-04）
        self.setTextFormat(Qt.PlainText)
        self._header = header

    def mouseDoubleClickEvent(self, event) -> None:
        col = self._header.parent()
        if isinstance(col, _ListColumn()) and col.is_collapsed():
            return   # 折叠态首次单击已展开，双击不再弹重命名编辑框
        self._header._start_rename(event)


class ListHeader(QWidget):
    """列表头部：标题（双击重命名）+ 计数 + "⋯"菜单（重命名/删除）"""

    signal_title_changed = Signal(str, str)   # list_id, new_title
    signal_delete_requested = Signal(str)     # list_id
    signal_fund_watch = Signal(str, bool)     # list_id, enabled 资金分配监视
    signal_fund_export = Signal(str)          # list_id 导出资金记录 Excel
    signal_duplicate_requested = Signal(str)  # list_id（复制列表含卡片）
    signal_batch_archive = Signal(str)        # list_id（已完成列：批量归档）
    signal_print_cards = Signal(str)          # list_id（勾选卡片后打印）

    def __init__(self, board_list: BoardList, parent=None):
        super().__init__(parent)
        self._lst = board_list
        self._drag_press_pos: QPoint | None = None   # 整列拖拽起点（None=未按下）

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 6)
        layout.setSpacing(6)

        # 列头色点已移除：它取的是 `crc32(list_id) % 7`——跨进程稳定，
        # 但**没有任何含义**。用户会合理地把它读成状态（蓝=待办/橙=进行中/
        # 绿=完成），而实际上删掉一列再新建同名列就会换色。一个稳定的假
        # 信号比没有信号更糟：它会被当真。列头的信息量由标题与计数徽章承担。

        # 资金分配监视泳道徽记（启用监视的列才显示）
        self._fund_mark = QLabel("💰")
        self._fund_mark.setToolTip(tr("资金分配监视泳道"))
        self._fund_mark.setVisible(board_list.fund_watch)
        layout.addWidget(self._fund_mark)

        self._title_label = _TitleLabel(board_list.title, self)
        self._title_label.setObjectName("listTitle")
        layout.addWidget(self._title_label, 1)

        self._count_label = QLabel()
        self._count_label.setObjectName("listCount")
        layout.addWidget(self._count_label)

        self._collapse_btn = QPushButton("▾")
        self._collapse_btn.setObjectName("listCollapseBtn")
        self._collapse_btn.setFixedSize(24, 24)
        self._collapse_btn.setCursor(Qt.PointingHandCursor)
        self._collapse_btn.setToolTip(tr("折叠 / 展开列表"))
        self._collapse_btn.clicked.connect(self._on_collapse_clicked)
        layout.addWidget(self._collapse_btn)

        from app.views.toolbar import _HeaderMenuButton   # 延迟：会成环
        self._menu_btn = _HeaderMenuButton(self)
        self._menu_btn.setToolTip(tr("列表操作"))
        self._menu_btn.clicked.connect(self._show_menu)
        layout.addWidget(self._menu_btn)
        # 不隐藏、只"幽灵化"：布局空间常驻，悬停才点亮，避免列头高度闪动

        # 列表操作菜单
        self._menu = QMenu(self)
        self._act_rename = QAction(tr("重命名"), self._menu)
        self._act_duplicate = QAction(tr("复制列表（含卡片）"), self._menu)
        self._act_delete = QAction(tr("删除列表"), self._menu)
        self._act_fund_watch = QAction(tr("资金分配监视"), self._menu)
        self._act_fund_watch.setCheckable(True)
        self._act_fund_watch.setChecked(board_list.fund_watch)
        # 导出 Excel（仅资金监视泳道可见）
        self._act_fund_export = QAction(tr("导出 Excel…"), self._menu)
        self._act_fund_export.setVisible(board_list.fund_watch)
        # 批量归档（仅「已完成」列可见）：勾选要归档的卡片一次清走。
        # 列名判定与卡片徽标同口径（见 is_done_list_title），列改名后自动跟随。
        self._act_batch_archive = QAction(tr("批量归档…"), self._menu)
        self._act_batch_archive.setVisible(_is_done_list(board_list.title))
        # 打印：勾选列内卡片后按「标题 / 截止时间 / 备注」三列出一份纸面清单。
        # 与列内容有关、不改数据，所以紧挨着批量归档放在前半段（后半段是
        # 资金类能力与删除）
        self._act_print = QAction(tr("打印…"), self._menu)
        self._menu.addAction(self._act_rename)
        self._menu.addAction(self._act_duplicate)
        self._menu.addAction(self._act_batch_archive)
        self._menu.addAction(self._act_print)
        self._menu.addSeparator()
        self._menu.addAction(self._act_fund_watch)
        self._menu.addAction(self._act_fund_export)
        self._menu.addAction(self._act_delete)
        self._act_rename.triggered.connect(self._start_rename)
        self._act_duplicate.triggered.connect(
            lambda: self.signal_duplicate_requested.emit(self._lst.id))
        self._act_batch_archive.triggered.connect(
            lambda: self.signal_batch_archive.emit(self._lst.id))
        self._act_print.triggered.connect(
            lambda: self.signal_print_cards.emit(self._lst.id))
        self._act_delete.triggered.connect(
            lambda: self.signal_delete_requested.emit(self._lst.id))
        self._act_fund_watch.toggled.connect(self._on_fund_watch_toggled)
        self._act_fund_export.triggered.connect(
            lambda: self.signal_fund_export.emit(self._lst.id))
        # 菜单关闭后按光标实际位置决定是否保持点亮（避免菜单开着时误熄灭）
        self._menu.aboutToHide.connect(
            lambda: self._menu_btn.set_active(self.underMouse()))

    def _on_fund_watch_toggled(self, checked: bool) -> None:
        self._fund_mark.setVisible(checked)
        self.signal_fund_watch.emit(self._lst.id, checked)

    def _show_menu(self) -> None:
        _popup_menu(self._menu, self._menu_btn.mapToGlobal(
            QPoint(0, self._menu_btn.height() + 2)))

    def _on_collapse_clicked(self) -> None:
        col = self.parent()
        if isinstance(col, _ListColumn()):
            col.toggle_collapsed()

    def enterEvent(self, event) -> None:
        """悬停列头点亮"⋯"菜单按钮"""
        self._menu_btn.set_active(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        # 菜单用 exec() 弹出（阻塞）期间光标已离开列头，此时不能熄灭"⋯"，
        # 否则菜单还开着按钮却灭了。QMenu 无 isOpen()（Qt6 只此一处判据是
        # isVisible），调用不存在的 API 会抛 AttributeError——而展开列时列头
        # 会因位置变化收到 Leave，异常直接从 setVisible 逸出并截断状态同步，
        # 表现为"展开后添加卡片按钮不见了"。
        if not self._menu.isVisible():
            self._menu_btn.set_active(False)
        super().leaveEvent(event)

    def set_collapsed_mark(self, collapsed: bool) -> None:
        """折叠态箭头：▸ 折叠 / ▾ 展开；折叠态加深颜色便于发现展开入口

        颜色由 QSS 的动态属性选择器 [collapsed="true"] 决定，不再逐次
        重设样式表（列头在展开/折叠时会同步收到 Leave，样式表重设会拖长
        这条同步路径）。
        """
        self._collapse_btn.setText("▸" if collapsed else "▾")
        _set_prop(self._collapse_btn, "collapsed", bool(collapsed))

    def update_count(self, n: int, total: int | None = None) -> None:
        """列头计数：过滤态显示「命中/总数」，避免被误读成"卡片丢了" """
        self._count_label.setText(f"{n}/{total}" if total is not None
                                  and total != n else str(n))

    def set_list(self, board_list: BoardList) -> None:
        """增量刷新：重指向模型对象并同步标题文本"""
        self._lst = board_list
        self._title_label.setText(board_list.title)
        # 资金监视标记与菜单勾选随模型同步（setChecked 同值不触发 toggled，
        # 不会与 _on_fund_watch_toggled 成环）
        self._fund_mark.setVisible(board_list.fund_watch)
        self._act_fund_watch.setChecked(board_list.fund_watch)
        self._act_fund_export.setVisible(board_list.fund_watch)
        # 列改名可能进入/离开「已完成」列：批量归档入口随之显隐
        self._act_batch_archive.setVisible(_is_done_list(board_list.title))

    def reapply_theme(self) -> None:
        """主题切换后同步头部状态（配色由看板级样式表统一下发）

        列头要**显式重绘**：`#listTitle` 的颜色只写在父级（BoardView）的
        样式表里，Qt 只保证父级重绘，子标签不一定会被重画——皮肤切到
        深底（终端）时列头标题会留着上一个皮肤的近黑字。
        """
        self.update()
        col = self.parent()
        self.set_collapsed_mark(
            col.is_collapsed() if isinstance(col, _ListColumn()) else False)
        self._menu_btn.reapply()

    def retexts(self) -> None:
        """语言切换：刷新列头菜单与提示文案"""
        self._act_rename.setText(tr("重命名"))
        self._act_delete.setText(tr("删除列表"))
        self._act_duplicate.setText(tr("复制列表（含卡片）"))
        self._act_batch_archive.setText(tr("批量归档…"))
        self._act_print.setText(tr("打印…"))
        self._act_fund_watch.setText(tr("资金分配监视"))
        self._act_fund_export.setText(tr("导出 Excel…"))
        self._fund_mark.setToolTip(tr("资金分配监视泳道"))
        self._collapse_btn.setToolTip(tr("折叠 / 展开列表"))
        self._menu_btn.setToolTip(tr("列表操作"))

    def _start_rename(self, event=None) -> None:
        # 双击标题/按钮传入 QMouseEvent；QAction.triggered 传入 False(bool)
        if isinstance(event, QMouseEvent) and event.button() != Qt.LeftButton:
            return
        finish_active_rename(cancel=True)   # 全局同时只有一个重命名编辑器
        edit = _RenameEdit(self)
        edit.setGeometry(self._title_label.rect())
        edit.selectAll()
        edit.installEventFilter(self)
        global _ACTIVE_RENAME
        _ACTIVE_RENAME = edit
        _sync_rename_filter(self)   # 编辑器已存在 → 装上点击守卫
        edit.show()
        edit.setFocus()

    def eventFilter(self, obj, event) -> bool:
        # Esc 取消重命名（窗口级 QShortcut 命中前的兜底路径）
        if (event.type() == QEvent.KeyPress and obj is _ACTIVE_RENAME
                and event.key() == Qt.Key_Escape):
            finish_active_rename(cancel=True)
            return True
        return super().eventFilter(obj, event)

    # ── 整列拖拽（按住列表头拖动重排；位移超阈值才生效，单击/双击不受影响）──

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.LeftButton and _ACTIVE_RENAME is None):
            self._drag_press_pos = event.position().toPoint()
            # 接受按下：本次手势归列头（拖列 / 单击展开折叠列）。不接受就会
            # 冒泡到主窗口——窗口的"空白处拖动"逻辑会拿走鼠标抓取权，于是
            # 拖列变成拖窗，列头连后续的 move/release 都收不到
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        col = self.parent()
        if (self._drag_press_pos is not None
                and event.buttons() & Qt.LeftButton
                and isinstance(col, _ListColumn())
                and (event.position().toPoint() - self._drag_press_pos)
                .manhattanLength() > AppConfig.LIST_DRAG_THRESHOLD):
            self._drag_press_pos = None      # 只触发一次
            if col.is_filtered():
                # 与卡片拖拽同款反馈：无声无息会让用户反复试
                col.signal_drag_blocked.emit()
                return
            self._start_list_drag()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        # 折叠列：单击头部任意处（按住未拖动）即展开——标题是头部最宽的
        # 命中区，排除它会让"点标题没反应"像列卡死了
        if (event.button() == Qt.LeftButton
                and self._drag_press_pos is not None
                and _ACTIVE_RENAME is None):
            col = self.parent()
            if isinstance(col, _ListColumn()) and col.is_collapsed():
                col.toggle_collapsed()
        self._drag_press_pos = None
        super().mouseReleaseEvent(event)

    def _start_list_drag(self) -> None:
        """启动整列拖拽（列头）"""
        col = self.parent()
        if isinstance(col, _ListColumn()):
            _begin_list_drag(self, self._lst)


class _RenameEdit(QLineEdit):
    """列表标题重命名编辑器（全局同时只存在一个，见 _ACTIVE_RENAME）"""

    def __init__(self, header: "ListHeader"):
        super().__init__(header._lst.title, header._title_label)
        self._header = header
        self.setObjectName("renameEdit")
        self.returnPressed.connect(self.commit)
        # 注意：不挂 editingFinished（失焦提交）——Qt.Tool 窗口焦点链不可靠，
        # 关闭时机统一由点击过滤器 / Esc / 折叠 / 隐藏等显式路径驱动

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            # Tab 失焦也要收口：否则编辑框悬空盖在标题上（视觉重影）。
            # 先提交（此刻编辑器仍是焦点件），再按 Tab 方向移交焦点
            forward = event.key() != Qt.Key_Backtab
            self.commit()
            self._header.focusNextPrevChild(forward)
            event.accept()
            return
        super().keyPressEvent(event)

    def commit(self) -> None:
        global _ACTIVE_RENAME
        if _ACTIVE_RENAME is not self:
            return
        _ACTIVE_RENAME = None
        new_title = self.text().strip()
        self.deleteLater()
        _sync_rename_filter(self)   # 编辑器已关闭 → 卸掉点击守卫
        if new_title and new_title != self._header._lst.title:
            self._header.signal_title_changed.emit(
                self._header._lst.id, new_title)

    def cancel(self) -> None:
        global _ACTIVE_RENAME
        if _ACTIVE_RENAME is not self:
            return
        _ACTIVE_RENAME = None
        self.blockSignals(True)
        self.deleteLater()
        _sync_rename_filter(self)


_ACTIVE_RENAME: "_RenameEdit | None" = None


def _sync_rename_filter(widget) -> None:
    """把"是否有重命名编辑器"的状态同步给所在 BoardView（安装/卸载过滤器）"""
    from app.views.board_view import BoardView   # 延迟：模块级会成环
    p = widget.parent()
    while p is not None:
        if isinstance(p, BoardView):
            p._attach_rename_filter()
            return
        p = p.parent()


def finish_active_rename(cancel: bool = False) -> bool:
    """关闭当前重命名编辑器（默认提交，cancel=True 丢弃）；返回是否有关闭

    macOS 上 Qt.Tool 窗口不参与常规焦点链，"失焦提交"可能不触发，
    编辑器会残留堆叠（表现为列标题重影）。因此编辑器全局唯一，
    并在折叠 / 隐藏 / Esc / 点击其他位置时显式关闭。
    """
    global _ACTIVE_RENAME
    edit = _ACTIVE_RENAME
    if edit is None:
        return False
    if not shiboken6.isValid(edit):
        # 编辑器随旧列被 deleteLater 销毁（refresh 未先经过提交路径时），
        # 只清理悬空引用，不再触碰底层对象
        _ACTIVE_RENAME = None
        return False
    if cancel:
        edit.cancel()
    else:
        edit.commit()
    return True


