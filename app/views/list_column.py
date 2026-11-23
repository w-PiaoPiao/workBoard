# -*- coding: utf-8 -*-
"""看板列表列控件（自 board_view.py 纯移动拆出，A-4/4.1）

ListColumn：列头容器、卡片滚动区、折叠/展开、列内落点判定与自动滚动、
整列拖拽、AddCardButton（列尾虚线占位）/ _CardDropButton（拖卡到
「归档」/「今日」按钮即执行动作）/ _ListsHost。

BoardView 是壳（分帧构建、工具栏、搜索过滤、板级样式表），仍在
board_view.py；本模块对它的引用走函数内延迟 import（模块级会成环）。
"""

from __future__ import annotations

import bisect
import json
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import logging

from app.config import AppConfig
from app.i18n import tr
from app.models.board import BoardList, Card
from app.views import motion, tokens
from app.views.board_common import (
    MIME_CARD,
    MIME_CARDS,
    MIME_LIST,
    _MAX_WIDGET_H,
    _begin_list_drag,
    _decode_mime_id,
    _popup_menu,
    _set_prop,
)
from app.views.card_widget import CardWidget, _is_done_list
from app.views import list_header as _list_header_mod
from app.views.list_header import ListHeader

if TYPE_CHECKING:   # 仅类型检查：运行时父链向上找看板壳，函数内延迟导入防成环
    from app.views.board_view import BoardView


logger = logging.getLogger(__name__)


class ListColumn(QFrame):
    """看板列表列（头部 + 卡片区 + 添加按钮）"""

    signal_card_move = Signal(str, str, int)   # card_id, target_list_id, index
    signal_cards_move = Signal(list, str, int)  # card_ids, target_list_id, index（成组）
    signal_add_card = Signal(str)              # list_id
    signal_add_from_template = Signal(str, str)  # list_id, 模板名
    signal_title_changed = Signal(str, str)
    signal_delete_list = Signal(str)
    signal_drag_blocked = Signal()             # 过滤态下拖拽被拒（→ 看板 toast）
    signal_list_move = Signal(str, str, bool)  # moved_list_id, target_list_id, insert_before
    signal_collapsed_changed = Signal(str, bool)  # list_id, collapsed
    signal_fund_watch = Signal(str, bool)      # list_id, enabled 资金分配监视
    signal_fund_export = Signal(str)           # list_id 导出资金记录 Excel
    signal_duplicate_requested = Signal(str)   # list_id（复制列表含卡片）
    signal_batch_archive = Signal(str)         # list_id（已完成列：批量归档）
    signal_print_cards = Signal(str)           # list_id（勾选卡片后打印）
    signal_files_dropped = Signal(str, list)   # list_id, [本地文件路径]（拖文件建卡）

    COLLAPSED_HEIGHT = 52        # 折叠态高度（仅剩标题栏）

    def __init__(self, board_list: BoardList, parent=None,
                 owner: "BoardView | None" = None):
        super().__init__(parent)
        self._lst = board_list
        # A-5/4.2：建卡处卡片信号直连的下游 BoardView（建列时传入；
        # 父链解析作为兜底——测试直构列表时不经过 BoardView）
        self._owner_bv = owner
        self._card_widgets: list[CardWidget] = []
        self._hint: QLabel | None = None
        self._collapsed = False
        self._visible_cards: list[Card] | None = None   # None=显示全部（过滤态为子集）
        self._collapse_anim: QPropertyAnimation | None = None
        self._anim_height = float(self.COLLAPSED_HEIGHT)  # 折叠过渡的高度插值目标
        # 列几何指纹：(卡片 id 序, 各卡内容指纹, 折叠态)。未变化时
        # refresh_cards 跳过 updateGeometry 与双重列高同步
        self._geom_key: tuple | None = None
        # 拖拽落点快照（host 内 y 中点，升序）：dragEnter 时重建；
        # _drop_mids_widgets 记录快照对应的控件序列，refresh 后失效重建
        self._drop_mids: list[int] | None = None
        self._drop_mids_widgets: list | None = None
        # 文件拖拽判定缓存（A-9）：(mime, paths|None)，dragEnter 填充、
        # dragMove 复用，dragLeave/drop 清空
        self._files_drag_cache: tuple | None = None
        # 落点指示线当前指向的插入位（overlay 不占布局，见 _update_drop_indicator_at）
        self._drop_indicator_index: int | None = None
        # 整列拖拽起点（列身空白处按下；None=未按下）
        self._drag_press_pos: QPoint | None = None
        # 父链上的看板横向滚动区缓存（构造后父链稳定）
        self._board_scroll_cache: QScrollArea | None = None
        # 以下三者在构造后半段才建立；sizeHint 可能在构造途中被查询，
        # 先占位避免 _content_height 取到未定义属性
        self._header: ListHeader | None = None
        self._scroll: QScrollArea | None = None
        self._add_btn: AddCardButton | None = None
        self.setAcceptDrops(True)

        self.setObjectName("listColumn")

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 8)
        root.setSpacing(6)

        self._header = ListHeader(board_list, self)
        self._header.signal_title_changed.connect(self.signal_title_changed)
        self._header.signal_delete_requested.connect(self.signal_delete_list)
        self._header.signal_fund_watch.connect(self.signal_fund_watch)
        self._header.signal_fund_export.connect(self.signal_fund_export)
        self._header.signal_duplicate_requested.connect(
            self.signal_duplicate_requested)
        self._header.signal_batch_archive.connect(self.signal_batch_archive)
        self._header.signal_print_cards.connect(self.signal_print_cards)
        root.addWidget(self._header)

        # 卡片滚动区
        self._scroll = QScrollArea()
        self._scroll.setObjectName("columnScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)
        self._cards_host = QWidget()
        self._cards_host.setObjectName("cardsHost")
        self._cards_layout = QVBoxLayout(self._cards_host)
        self._cards_layout.setContentsMargins(2, 2, 2, 2)
        self._cards_layout.setSpacing(8)
        self._cards_layout.addStretch(1)
        self._scroll.setWidget(self._cards_host)
        root.addWidget(self._scroll, 1)

        # 卡片拖拽插入指示线（overlay 定位，不占布局——见
        # _update_drop_indicator_at 顶部的说明）
        self._drop_indicator = QFrame(self._cards_host)
        self._drop_indicator.setObjectName("dropIndicator")
        self._drop_indicator.setFixedHeight(3)
        self._drop_indicator.hide()

        # 拖拽到视口边缘的自动滚动（横向看板区 + 本列纵向）
        self._drag_hovering = False
        self._auto_scroll_timer = QTimer(self)
        self._auto_scroll_timer.setInterval(AppConfig.DRAG_AUTO_SCROLL_MS)
        self._auto_scroll_timer.timeout.connect(self._auto_scroll_tick)

        # 添加按钮
        self._add_btn = AddCardButton(tr("+ 添加卡片"))
        self._add_btn.clicked.connect(self._on_add_clicked)
        root.addWidget(self._add_btn)

        self.refresh_cards()

    # ── 添加卡片：有模板时先给一个选择 ────────────────────

    def _on_add_clicked(self) -> None:
        """列尾「+ 添加卡片」：有模板时先弹"空白卡片 / 模板…"菜单

        模板的入口放在这里而不是工具栏：它是"新建一张卡"的一种方式，
        与"空白卡片"并列最自然；没有模板时退化为原来的直接新建，
        老用户的操作一步都不会多。
        """
        names = self._template_names()
        if not names:
            self.signal_add_card.emit(self._lst.id)
            return
        menu = QMenu(self)
        picked: dict = {}
        act_blank = menu.addAction(tr("空白卡片"))
        picked[act_blank] = ""
        menu.addSeparator()
        fm = menu.fontMetrics()
        for name in names:
            act = menu.addAction(tr("模板：{name}").format(name=name))
            picked[act] = name
        chosen = _popup_menu(
            menu, self._add_btn.mapToGlobal(
                QPoint(0, -menu.sizeHint().height() - 4)))
        menu.deleteLater()
        if chosen is None:
            return
        if chosen is act_blank:
            self.signal_add_card.emit(self._lst.id)
            return
        name = picked.get(chosen)
        if name:
            self.signal_add_from_template.emit(self._lst.id, name)

    def _template_names(self) -> list[str]:
        bv = self._board_view()
        return bv.template_names() if bv is not None else []

    # ── 整列拖拽：列身空白处按下并拖动即搬走整列 ──────────────

    def mousePressEvent(self, event) -> None:
        """列身空白处按下 → 记起点并**接受**事件

        卡片、"+ 添加卡片"、列头都有各自的按下处理并各自接受，冒泡到这里
        的只剩列内空白（卡片下方、列边距）。这里必须接受：不接受就会一路
        冒泡到主窗口，被"空白处拖动整个窗口"接手——列内空白拖动应当是搬列。
        """
        if event.button() == Qt.LeftButton and _list_header_mod._ACTIVE_RENAME is None:
            self._drag_press_pos = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (self._drag_press_pos is not None
                and event.buttons() & Qt.LeftButton
                and (event.position().toPoint() - self._drag_press_pos)
                .manhattanLength() > AppConfig.LIST_DRAG_THRESHOLD):
            self._drag_press_pos = None      # 只触发一次
            if self.is_filtered():
                self.signal_drag_blocked.emit()   # 同列头：给解释而非沉默
                return
            _begin_list_drag(self, self._lst)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_press_pos = None
        super().mouseReleaseEvent(event)

    # ── 数据刷新 ──────────────────────────────────────────

    def list_id(self) -> str:
        return self._lst.id

    def board_list(self) -> BoardList:
        """当前列表模型（卡片顺序查询用：成组拖拽按列内顺序取 id）"""
        return self._lst

    def set_list(self, board_list: BoardList,
                 visible_cards: list[Card] | None = None) -> None:
        """增量刷新：重指向模型对象并同步整列内容（可带过滤子集）"""
        self._lst = board_list
        self._visible_cards = visible_cards
        # 过滤态落点不可靠，禁用拖放。折叠列**保持可接收**：拖到折叠列
        # 会先自动展开再落点（见 dragEnterEvent），否则"看板列太多先折起来"
        # 的状态下就没法往这些列拖卡片
        self.setAcceptDrops(visible_cards is None)
        self._header.set_list(board_list)
        self.refresh_cards()

    def set_visible_cards(self, visible_cards: list[Card] | None) -> None:
        """搜索过滤：只更新可见卡片子集（可见集相同则跳过，避免逐键刷新）

        短路比较按 id 序而非 dataclass 全字段深比较：Card 的 checklist/
        attachments 是深列表，逐键输入时每列全量深比较比渲染还贵；
        这里只负责"哪些卡可见"，字段级变更由 refresh_cards 的内容指纹兜底。
        None（未过滤）与 []（过滤后为空）语义不同（拖放开关），不视为相同。
        """
        old = self._visible_cards
        if (old is None) == (visible_cards is None):
            if old is None or [c.id for c in old] == [c.id for c in visible_cards]:
                return
        self._visible_cards = visible_cards
        self.setAcceptDrops(visible_cards is None)
        self.refresh_cards()

    def _is_done_column(self) -> bool:
        """本列是否「已完成」列（列标题判定，见 _is_done_list）"""
        return _is_done_list(self._lst.title)

    def _make_card_widget(self, card: Card,
                          in_done_column: bool = False) -> CardWidget:
        """建卡并把卡片信号直连 BoardView（A-5/4.2）

        此前经列层 ~17 个零加工转发信号二跳（cw → col → bv，信号与槽
        各多一跳）。直连后列层只保留 move/collapse/files_dropped 与
        列头族——带列身份加工的（add/template/title/fund 族）不在此列。
        """
        cw = CardWidget(card, in_done_column=in_done_column)
        bv = self._owner_bv or self._board_view()
        if bv is None:      # 父链未挂 BoardView（隔离构造/测试）：卡片无下游
            return cw
        # 有加工的（补 list_id / 视图态切换）→ BoardView 的 _on_* 方法
        cw.signal_edit_requested.connect(bv._on_card_edit)
        cw.signal_done_toggled.connect(bv._on_card_done)
        cw.signal_delete_requested.connect(bv._on_card_delete)
        cw.signal_card_ctrl_clicked.connect(bv._on_card_ctrl_clicked)
        cw.signal_card_shift_clicked.connect(bv._on_card_shift_clicked)
        cw.signal_label_clicked.connect(bv._on_label_clicked)
        # 零加工的 → 直连 BoardView 的同名出站信号（控制器侧接线不变）
        cw.signal_card_pomo.connect(bv.signal_card_pomo)
        cw.signal_card_archive.connect(bv.signal_card_archive)
        cw.signal_card_star.connect(bv.signal_card_star)
        cw.signal_card_workdir_open.connect(bv.signal_card_workdir_open)
        cw.signal_card_workdir_set.connect(bv.signal_card_workdir_set)
        cw.signal_card_duplicate.connect(bv.signal_card_duplicate)
        cw.signal_card_attachment_open.connect(bv.signal_card_attachment_open)
        cw.signal_card_priority.connect(bv.signal_card_priority)
        cw.signal_card_due_set.connect(bv.signal_card_due_set)
        cw.signal_card_save_template.connect(bv.signal_card_save_template)
        # "移动到列表"复用拖拽落位信号（插到目标列顶部，index=0）
        cw.signal_card_move_to.connect(
            lambda cid, tid: bv.signal_card_move.emit(cid, tid, 0))
        # 过滤态起拖被拒：与列身拖拽被拒同一句解释（board_view._make_column 同款）
        cw.signal_drag_blocked.connect(bv._on_drag_blocked_toast)
        return cw

    def move_card_focus(self, from_card: "CardWidget", step: int) -> None:
        """列内方向键导航：移动键盘焦点到相邻卡片（越界停住）"""
        try:
            i = self._card_widgets.index(from_card)
        except ValueError:
            return
        j = i + step
        if 0 <= j < len(self._card_widgets):
            w = self._card_widgets[j]
            w.setFocus()
            # programmatic setFocus 不会触发 QScrollArea 自动滚动，
            # 长列里焦点会静默移出可视区，须显式滚到可见
            self._scroll.ensureWidgetVisible(w)

    def set_focusing_card(self, card_id: str | None) -> None:
        for cw in self._card_widgets:
            cw.set_focusing(card_id)

    def refresh_cards(self) -> None:
        """按可见卡片增量同步卡片控件（按 card.id 复用，滚动位置自然保留）"""
        source = (self._lst.cards if self._visible_cards is None
                  else self._visible_cards)
        cards = [c for c in source if not c.archived]   # 归档卡片不出现在看板
        reusable: dict[str, CardWidget] = {
            cw.card().id: cw for cw in self._card_widgets}
        ordered: list[CardWidget] = []
        appeared: list[CardWidget] = []
        done_column = self._is_done_column()
        for card in cards:
            cw = reusable.pop(card.id, None)
            if cw is None:
                cw = self._make_card_widget(card, done_column)
                appeared.append(cw)
            else:
                cw.update_from_model(card)
                # 列改名可能把本列变成/移出「已完成」列：复用中的卡片
                # 控件不会重建，必须显式同步（未变化时 O(1) 短路）
                cw.set_in_done_column(done_column)
            ordered.append(cw)
        self._dispose_card_widgets(list(reusable.values()))
        # 顺序未变（勾选完成/编辑保存等单卡变更）→ 布局无需重插；
        # 仅增删/移动造成顺序变化时才 remove+insert 保序
        if [cw.card().id for cw in self._card_widgets] != [c.id for c in cards]:
            for i, cw in enumerate(ordered):
                self._cards_layout.removeWidget(cw)
                self._cards_layout.insertWidget(i, cw)
        self._card_widgets = ordered

        # 新增卡片淡入：只在数量可控时播放，批量出现（搜索/过滤/导入）直接显示
        if 0 < len(appeared) <= AppConfig.ANIM_BATCH_LIMIT:
            for cw in appeared:
                motion.fade_in(cw, AppConfig.CARD_ANIM_MS)

        # 空列提示
        if not cards:
            if self._hint is None:
                hint_text = (tr("没有匹配的卡片") if self._visible_cards is not None
                             else tr("还没有卡片，点击下方添加"))
                hint = QLabel(hint_text)
                hint.setObjectName("columnHint")
                hint.setAlignment(Qt.AlignCenter)
                hint.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                self._hint = hint
                self._cards_layout.insertWidget(0, hint)
        elif self._hint is not None:
            self._cards_layout.removeWidget(self._hint)
            self._hint.deleteLater()
            self._hint = None

        self._header.update_count(
            len(cards),
            # "命中/总数"的总数排除归档卡（不渲染也不该进分母）
            total=(sum(1 for c in self._lst.cards if not c.archived)
                   if self._visible_cards is not None else None))
        # 列高随内容收缩：卡片增删都要重算 sizeHint，否则列高停在旧值。
        # 但仅当几何指纹变化时才需要——单卡勾选/编辑不改 id 序与内容指纹
        # （指纹覆盖 rebuild 渲染的全部字段），此时跳过 updateGeometry 与
        # 双重列高同步，否则一次变更全板每列白算两遍 sizeHint
        geom_key = (tuple(cw.card().id for cw in ordered),
                    tuple(cw._fingerprint for cw in ordered),
                    self._collapsed)
        if geom_key != self._geom_key:
            self._geom_key = geom_key
            self.updateGeometry()
            self._sync_height_to_content()
            self._sync_height_deferred()

    def _dispose_card_widgets(self, widgets: list[CardWidget]) -> None:
        """移除卡片控件：少量走淡出（延后销毁），批量直接销毁

        退场动画必须延后 deleteLater——立刻销毁会让动画还没播控件就没了。
        先脱离布局再原地淡出：脱离布局的控件保持最后几何位置继续绘制，
        因此呈现为"原地消失"而不是跳位。
        """
        animate = (motion.enabled() and 0 < len(widgets)
                   <= AppConfig.ANIM_BATCH_LIMIT and self.isVisible())
        for cw in widgets:
            self._cards_layout.removeWidget(cw)
            # 被悬停跟踪的卡销毁前先解除跟踪：动画退场期间收不到 Leave，
            # 残留的死 wrapper 会让下一次悬停的 _clear_hover 抛 RuntimeError
            cw._clear_hover()
            if animate:
                cw.setAttribute(Qt.WA_TransparentForMouseEvents, True)
                cw.setParent(self._cards_host)   # 同父调用不改几何，仅确保归属
                motion.fade_out(cw, AppConfig.CARD_EXIT_ANIM_MS,
                                on_finished=cw.deleteLater)
            else:
                cw.setParent(None)
                cw.deleteLater()

    # ── 样式 ──────────────────────────────────────────────

    def retexts(self) -> None:
        """语言切换：刷新列头、添加按钮与空态提示文案"""
        self._header.retexts()
        if self._add_btn is not None:
            self._add_btn.setText(tr("+ 添加卡片"))
        if self._hint is not None:
            self._hint.setText(
                tr("没有匹配的卡片") if self._visible_cards is not None
                else tr("还没有卡片，点击下方添加"))

    def reapply_frame_style(self) -> None:
        """配色由看板级样式表下发；此处同步拖放高亮属性并整列重绘

        整列 update() 是必要的：皮肤会改底色（浅纸→近黑终端），空态提示
        `#columnHint`、添加按钮这些子标签的颜色只写在父级样式表里，Qt
        不保证父级重绘时子控件跟着重画，会残留上一个皮肤的字色。
        """
        self._set_drop_highlight(self.property("drop") is True)
        self._header.update()
        self.update()

    def minimumSizeHint(self):
        """下界统一为折叠高度：展开态若钉死 200，短列就会留出空白"""
        return QSize(tokens.size(AppConfig.LIST_WIDTH), self.COLLAPSED_HEIGHT)

    def sizeHint(self):
        """展开态返回内容自然高度，折叠态仅剩标题栏

        配合布局项的对齐（Qt.AlignTop）让列"多高就多高"：卡片少时列下方
        直接露出看板背景，不再是拉满整屏的空面板；内容超过可视高度时由
        Qt 按可用空间自然钳住（列内滚动接管溢出）。

        这里刻意只报内容高度、不按可用高度预先截断：sizeHint 一旦依赖
        父级高度，父布局在窗口展开动画中会缓存旧值，长列会停在动画期的
        矮高度上再也不长（实测停在 408px 而非 568px）。
        """
        return QSize(tokens.size(AppConfig.LIST_WIDTH),
                     self.COLLAPSED_HEIGHT if self._collapsed
                     else self._content_height())

    def _content_height(self) -> int:
        """列内容自然高度（列头 + 卡片区 + 添加按钮 + 布局间距 + 边框）

        不能直接用 layout().sizeHint()：它以 QScrollArea 的 minimumSizeHint
        (88px) 为地板，对"卡片区实际只需 42px"的短列会多算出一大截空白。
        故按各部件显式求和，卡片区取 _cards_natural_height()；实测把列压到
        该高度后 scroll 仍能正常渲染（88 只是软下限，布局可下压）。

        边框必须计入：QSS 的 1px 边框占掉上下各 1px，不算进来则"恰好装下
        内容"的列会短 2px，触发一根多余的纵向滚动条——滚动条又把卡片挤窄，
        徽章行随之被裁。
        """
        lay = self.layout()
        if (lay is None or self._cards_host is None or self._header is None
                or self._add_btn is None):
            return self.COLLAPSED_HEIGHT
        m = lay.contentsMargins()
        return (self.frameWidth() * 2
                + m.top() + m.bottom()
                + self._header.sizeHint().height()
                + self._cards_natural_height()
                + self._add_btn.sizeHint().height()
                + lay.spacing() * 2)

    def _cards_natural_height(self) -> int:
        """卡片区在"最窄可用宽度"下的自然高度

        `_cards_host.sizeHint()` 不可直接信：卡片宿主走 heightForWidth
        （长标题要按列宽换行），sizeHint 是按某个旧宽度缓存下来的值，
        列宽/滚动条一变就偏小——实测 7 张两行卡 sizeHint 报 404、按实际
        列宽换行需要 449。列高按偏小值算就会停在半截，明明板底还有空间
        却冒出列内滚动条（用户截图即此形态）。故按列内最窄宽度取
        heightForWidth，与 sizeHint 取大者。

        宽度取"纵向滚动条也占位"的宽度（scroll 宽再减去滚动条宽）：
        QScrollArea 判断要不要出滚动条时，用**当前视口宽**（出滚动条时
        更窄）算出的换行高度——按无滚动条的宽算会得到偏矮的高度，于是
        「算出装得下→隐藏滚动条→卡片变宽变矮」与「出现滚动条→卡片变窄
        变高」两个状态互相卡死（实测卡在滚动条态、range 15px 永不消失）。
        垫掉滚动条宽后列高比实际需要高约 10px，但两态都装得下，不再震荡。
        """
        host = self._cards_host
        if host is None:
            return 0
        height = host.sizeHint().height()
        usable = host.width()
        if self._scroll is not None:
            usable = self._scroll.width()
            bar = self._scroll.verticalScrollBar()
            if bar is not None:
                usable -= bar.sizeHint().width()
        if usable > 0:
            wrapped = host.heightForWidth(usable)
            if wrapped > height:
                height = wrapped
        return height

    def _expanded_target_height(self) -> int:
        """展开态目标高度 = min(内容自然高度, 列表区可用高度)"""
        return max(self.COLLAPSED_HEIGHT,
                   min(self._expanded_height(), self._content_height()))

    def _expanded_height(self) -> int:
        """展开态可用高度：列表区可视高度（折叠动画的展开终点也用它）"""
        host = self.parentWidget()
        lay = host.layout() if host is not None else None
        if host is None or lay is None:
            return max(self.height(), self.COLLAPSED_HEIGHT)
        m = lay.contentsMargins()
        return max(self.COLLAPSED_HEIGHT,
                   host.height() - m.top() - m.bottom())

    def _sync_height_to_content(self) -> None:
        """把列高同步到内容应有的高度（卡内容变化/列宽变化后补救）

        Qt 在 sizeHint 变化时不会主动重排父布局中的本列项：实测内容已降
        到 209 而父布局项几何仍停在 233，列尾卡片被下方「+ 添加卡片」压住
        并冒出纵向滚动条，且给本列 updateGeometry / 父布局 invalidate /
        activate / 重投 LayoutRequest 都无效——只有下一次结构性变化（加入
        新卡）才连带修正。resize() 是实测最小可靠原语，本列无 resizeEvent
        副作用。

        目标值取 _expanded_target_height() = min(内容高度, 可用高度)。
        落定后纵向滚动条的有无会改变卡片可视宽、进而改变换行后的内容
        高度，故最多迭代 3 轮至高度稳定：否则"内容其实装得下、却因为
        算在偏小值上而卡着滚动条"的状态无法自愈（v1.0.7 回归点）。
        折叠态/过渡动画中由各自的状态机接管高度，不在此干预。
        """
        if self._collapsed or self._collapse_anim is not None:
            return
        if not self.isVisible():
            return
        for _ in range(3):
            target = self._expanded_target_height()
            if self.height() == target:
                return
            self.resize(self.width(), target)
            lay = self.layout()
            if lay is not None:
                lay.activate()   # 高度落定后让滚动区/卡片换行立刻重算

    def _sync_height_deferred(self) -> None:
        """延后一拍再同步列高

        refresh_cards 内同步读取内容高度拿到的是**旧值**：卡片的 sizeHint
        要等它自己的布局跑完才更新（实测同一帧内先是 233、稍后才是 209），
        此时 target == 当前高度，同步不做任何事，等于没修。故延后到下一轮
        事件循环再读一次。上下文传 self：列被销毁时自动取消，不会打到悬空
        对象上。
        """
        QTimer.singleShot(0, self, self._sync_height_to_content)

    # ── 列折叠（隐藏卡片区，仅剩标题栏） ────────────────────

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool, save: bool = True,
                      animate: bool = True) -> None:
        """切换列折叠；save=True 时通知控制器持久化状态

        animate=False 供初始状态恢复（_make_column）使用，避免建列时播动画。
        """
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        if animate and motion.enabled() and self.isVisible():
            self._start_collapse_anim(collapsed)
        else:
            self._stop_collapse_anim(finalize=True)
        if save:
            self.signal_collapsed_changed.emit(self._lst.id, collapsed)

    # ── 折叠过渡（只动高度，状态机在终点一次刷齐）───────────────
    #
    # 0.1.1 修复的"嵌合态"事故根因是"状态同步执行到一半被打断"。因此这里
    # 的动画只是纯视觉层：中间帧只改高度，其余状态一律在终点由
    # _apply_collapsed_ui() 一次性刷齐，不产生任何新的中间状态组合。

    def _get_column_height(self) -> float:
        return float(self._anim_height)

    def _set_column_height(self, value: float) -> None:
        self._anim_height = value
        self.setFixedHeight(max(1, int(round(value))))

    columnHeight = Property(float, _get_column_height, _set_column_height)

    def _start_collapse_anim(self, collapsed: bool) -> None:
        """起播折叠/展开过渡：只插值高度，终点才同步状态机"""
        self._stop_collapse_anim(finalize=False)
        start_h = self.height() or self.COLLAPSED_HEIGHT
        end_h = (self.COLLAPSED_HEIGHT if collapsed
                 else self._expanded_target_height())

        # 方向性状态立即生效（箭头/拖放/内容可见性），几何交给动画终点。
        # setVisible 会同步派发 Enter/Leave，事件处理器可能抛异常，逐项收敛。
        def guarded(fn) -> None:
            try:
                fn()
            except BaseException:
                logger.exception("列 %s 折叠过渡的事件处理器抛异常", self._lst.id)

        guarded(lambda: self._header.set_collapsed_mark(collapsed))
        # 折叠列仍接收拖放：进入时先自动展开（见 dragEnterEvent）
        guarded(lambda: self.setAcceptDrops(self._visible_cards is None))
        if not collapsed:
            # 展开：先恢复内容可见，随高度增长逐层露出（超出部分被裁剪）
            guarded(lambda: self._scroll.setVisible(True))
            guarded(lambda: self._add_btn.setVisible(True))

        anim = QPropertyAnimation(self, b"columnHeight", self)
        anim.setDuration(AppConfig.COLLAPSE_ANIM_MS)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.setStartValue(float(start_h))
        anim.setEndValue(float(end_h))
        anim.finished.connect(self._on_collapse_anim_finished)
        self._collapse_anim = anim
        anim.start()

    def _on_collapse_anim_finished(self) -> None:
        self._collapse_anim = None
        self._finish_collapse_anim()

    def _finish_collapse_anim(self) -> None:
        """结束过渡：清掉动画期的固定高度，把状态机按最终态一次刷齐"""
        self.setMinimumHeight(0)
        self.setMaximumHeight(_MAX_WIDGET_H)
        self._apply_collapsed_ui()

    def _stop_collapse_anim(self, finalize: bool) -> None:
        """停掉进行中的折叠动画（finalize=True 时顺带刷齐最终态）"""
        anim = self._collapse_anim
        if anim is not None:
            self._collapse_anim = None
            anim.finished.disconnect(self._on_collapse_anim_finished)
            anim.stop()
            anim.deleteLater()
        if finalize:
            self._finish_collapse_anim()

    def hideEvent(self, event) -> None:
        """隐藏时收尾进行中的折叠动画，避免停在中间高度"""
        if self._collapse_anim is not None:
            self._stop_collapse_anim(finalize=True)
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        """列宽变化（界面密度档位切换）后重算列高

        列宽变了卡片就要重新换行，内容自然高度随之变化；Qt 不会因本列
        sizeHint 变化而主动重排，需延后一拍按新内容同步高度。只认宽度
        变化，避免高度同步（resize）自身触发无谓重算。
        """
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._sync_height_deferred()

    # ── 悬停态清扫（列级兜底）─────────────────────────────

    def _clear_cards_hover(self) -> None:
        """清掉本列全部卡片的悬停态（删除按钮显隐的兜底收口）

        Qt 先派发列的 Enter、再派发卡的 Enter（实测），所以这里即使清掉
        光标正压着的那张卡，紧接着它自己的 Enter 会把按钮显示回来。
        "同列从 A 划到 B"不触发列级 Enter，那一段由看板的悬停跟踪兜住
        （CardWidget.enterEvent → BoardView._on_card_hover）。
        """
        for cw in self._card_widgets:
            cw._clear_hover()

    def enterEvent(self, event) -> None:
        self._clear_cards_hover()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        """光标离开整列：本列不可能再有悬停卡，一律复位

        "鼠标移开后 ✕ 不消失"最直接的兜底路径（列间移动是最频繁的动作）
        """
        self._clear_cards_hover()
        super().leaveEvent(event)

    def _apply_collapsed_ui(self) -> None:
        """把 _collapsed 对应的全部 UI 状态一次性刷齐（幂等）

        曾出现"执行到一半被打断"的嵌合态：滚动区已显示但尺寸策略/箭头/
        添加按钮仍停留在折叠态 → 展开后列卡在 400px 居中且没有添加按钮。
        策略先于可见性设置，末尾强制同步重排父布局，保证任何时刻落盘的
        布局都是一致的最终态。

        另一条截断路径：setVisible / 重排会**同步**派发 Enter/Leave 等事件
        （展开时列头因位置变化收到 Leave，折叠时卡片收到 Hide），事件处理器
        里抛出的异常会从 setVisible 逸出、跳过其后的全部同步。故逐项收敛
        异常，先把最终态刷齐，再把首个异常交给日志——不再让 UI 停在中间态。
        """
        collapsed = self._collapsed
        # 折叠列高度收窄为标题栏（固定策略），未折叠列拉伸填满
        policy = QSizePolicy(QSizePolicy.Preferred,
                             QSizePolicy.Fixed if collapsed
                             else QSizePolicy.Expanding)
        self.setSizePolicy(policy)

        first_error: BaseException | None = None

        def step(fn) -> None:
            nonlocal first_error
            try:
                fn()
            except BaseException as exc:   # 事件处理器异常：记下后继续刷状态
                if first_error is None:
                    first_error = exc

        step(lambda: self._scroll.setVisible(not collapsed))
        step(lambda: self._add_btn.setVisible(not collapsed))
        # 过滤态(搜索/今日)落点不可靠,拖放保持禁用,不能被折叠切换覆盖
        self.setAcceptDrops(self._visible_cards is None)
        step(lambda: self._header.set_collapsed_mark(collapsed))
        self.updateGeometry()
        host = self.parentWidget()
        lay = host.layout() if host is not None else None
        if lay is not None:
            step(lay.invalidate)
            step(lay.activate)   # 同步按最终态重排，不给中间态留渲染窗口
        if first_error is not None:
            logger.error("列 %s 折叠状态同步期间事件处理器抛异常"
                         "（UI 已按最终态刷齐）", self._lst.id,
                         exc_info=first_error)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    # ── 拖放 ──────────────────────────────────────────────

    def is_filtered(self) -> bool:
        """搜索/今日聚焦过滤态：整列拖拽不可用（卡片拖放由 acceptDrops 拦截）"""
        return self._visible_cards is not None

    def _set_drop_highlight(self, on: bool) -> None:
        """整列拖拽悬停时的落点高亮（accent 边框）

        用动态属性 [drop="true"] 驱动 QSS，不再整块重设样式表——拖拽过程中
        dragEnter/dragLeave 会频繁切换，重设样式表会让整列子树反复 re-polish。
        """
        _set_prop(self, "drop", bool(on))

    def _rebuild_drop_mids(self) -> None:
        """拖拽进入时缓存各卡插入判定点（host 内 y 中点，升序）

        用 host 相对坐标：拖拽期间纵向自动滚动只改视口偏移，host 内
        布局不变，快照始终有效；dragMove（60-125Hz）与自动滚动 tick
        （30ms）不再逐卡 mapToGlobal。快照与控件序列对象绑定，refresh
        （换新列表对象）后由 _drop_index_from_y 检出并就地重建。
        """
        self._drop_mids = [
            cw.mapTo(self._cards_host, QPoint(0, 0)).y() + cw.height() // 2
            for cw in self._card_widgets
        ]
        self._drop_mids_widgets = self._card_widgets

    def _drop_index_from_y(self, y_global: int) -> int:
        """根据全局 y 坐标计算插入位置（卡片序号；对快照二分）"""
        if (self._drop_mids is None
                or getattr(self, "_drop_mids_widgets", None)
                is not self._card_widgets):
            # 拖拽期间 refresh（跨天自动归档/拖拽中 Ctrl+Z，exec 的原生
            # 模态循环仍派发事件）会重建控件序列——过期快照让二分落点
            # 整体偏一位（A-3），就地重建
            self._rebuild_drop_mids()
        host_y = self._cards_host.mapFromGlobal(QPoint(0, y_global)).y()
        # 与原逐卡扫描等价：返回第一个「y < 中点」的卡片位置
        return bisect.bisect_right(self._drop_mids, host_y)

    def _raw_index_from_visible(self, vis_index: int) -> int:
        """可见序插入位 → 卡片列表 raw 序（含归档卡）插入位

        列内可能含归档卡（仍在 lst.cards 里、不渲染，refresh_cards 同款
        过滤）：控制器按 raw 序插入，插入点之前每有一张归档卡，用可见序
        直接当 raw 序落点就整体前移一位。无过滤与过滤**两条路径都必须**
        换算——vis_index 的基准是 _card_widgets（剔除归档卡的渲染序列）。
        """
        cards = self._lst.cards
        source = (cards if self._visible_cards is None
                  else self._visible_cards)
        rendered = [c for c in source if not c.archived]
        if vis_index >= len(rendered):
            return len(cards)
        try:
            return cards.index(rendered[vis_index])
        except ValueError:
            return vis_index   # 理论不可达：渲染序列取自 cards

    # ── 拖拽落点指示线 + 视口边缘自动滚动 ───────────────────

    def _column_y_from_event(self, event) -> int:
        """把 dragEvent 的列内坐标换算为全局 y（落点判定用）"""
        return (event.position().toPoint().y()
                + self.mapToGlobal(QPoint(0, 0)).y())

    def _update_drop_indicator_at(self, global_y: int) -> None:
        """把插入指示线移到 global_y 对应的卡片间隙（位置不变则跳过）

        指示线不占布局（独立子控件按几何定位）：insertWidget 进卡片布局
        会把下方卡片整体下移十几像素，而 _drop_mids 快照是进入拖拽时的
        "无指示线"状态——光标落在受影响带内时二分判定会差一位。
        """
        index = self._drop_index_from_y(global_y)
        if index == self._drop_indicator_index:
            self._drop_indicator.show()
            return
        self._drop_indicator_index = index
        cards = self._card_widgets
        if not cards:
            y = 0
        elif index >= len(cards):
            y = cards[-1].geometry().bottom() + 1
        else:
            y = cards[index].geometry().top() - 2
        self._drop_indicator.setParent(self._cards_host)
        self._drop_indicator.setGeometry(
            0, y, self._cards_host.width(), self._drop_indicator.height())
        self._drop_indicator.show()
        self._drop_indicator.raise_()

    def _hide_drop_indicator(self) -> None:
        self._drop_indicator_index = None
        self._drop_indicator.hide()

    def _board_scroll_area(self) -> QScrollArea | None:
        """父链上的看板横向滚动区（列自身的纵向滚动区不在父链上）

        构造完成后父链稳定，缓存结果供自动滚动 tick（30ms）复用。
        """
        if self._board_scroll_cache is None:
            p = self.parent()
            while p is not None:
                if isinstance(p, QScrollArea):
                    self._board_scroll_cache = p
                    break
                p = p.parent()
        return self._board_scroll_cache

    def _auto_scroll_tick(self) -> None:
        """按鼠标全局位置滚动：看板横向 + 本列纵向（贴视口边缘时）

        纵向滚动会改变卡片的全局 y，滚动后需同步刷新插入线位置。
        """
        if not self._drag_hovering:
            return
        gp = QCursor.pos()
        edge = AppConfig.DRAG_AUTO_SCROLL_EDGE_PX
        step = AppConfig.DRAG_AUTO_SCROLL_STEP

        board_scroll = self._board_scroll_area()
        if board_scroll is not None:
            vp = board_scroll.viewport()
            if vp.rect().contains(vp.mapFromGlobal(gp)):
                local = vp.mapFromGlobal(gp)
                sb = board_scroll.horizontalScrollBar()
                if local.x() < edge:
                    sb.setValue(sb.value() - step)
                elif local.x() > vp.width() - edge:
                    sb.setValue(sb.value() + step)

        vp2 = self._scroll.viewport()
        if vp2.rect().contains(vp2.mapFromGlobal(gp)):
            local2 = vp2.mapFromGlobal(gp)
            vb = self._scroll.verticalScrollBar()
            if local2.y() < edge:
                vb.setValue(vb.value() - step)
            elif local2.y() > vp2.height() - edge:
                vb.setValue(vb.value() + step)
        self._update_drop_indicator_at(gp.y())

    def _board_view(self) -> "BoardView | None":
        """父链上的看板视图（列表拖拽指示条宿主；构造后父链稳定）"""
        p = self.parent()
        from app.views.board_view import BoardView   # 延迟：模块级会成环
        while p is not None and not isinstance(p, BoardView):
            p = p.parent()
        return p

    def _update_list_drop_indicator(self, event) -> None:
        """整列拖拽：在目标列前/后的列间隙显示竖向插入指示条

        卡片拖拽有插入线而整列拖拽只有落点高亮时，插前/插后只能靠
        松手验证；补一根与卡片插入线同款的竖条（落点列左/右半判定
        与 dropEvent 的 insert_before 逻辑一致）。
        """
        bv = self._board_view()
        if bv is not None:
            bv.show_list_drop_indicator(
                self, event.position().toPoint().x() < self.width() // 2)

    def _hide_list_drop_indicator(self) -> None:
        bv = self._board_view()
        if bv is not None:
            bv.hide_list_drop_indicator()

    def dragEnterEvent(self, event) -> None:
        if self._is_card_drag(event):
            self._expand_for_drop()
        if self._file_paths_cached(event) is not None:
            # 外部文件：拖到列上 = 在该列建卡并把文件作为附件
            self._set_drop_highlight(True)
            event.acceptProposedAction()
            return
        if event.mimeData().hasFormat(MIME_CARD) or event.mimeData().hasFormat(
                MIME_CARDS):
            self._drag_hovering = True
            self._rebuild_drop_mids()   # 快照与控件序列绑定，过期自动重建
            self._update_drop_indicator_at(self._column_y_from_event(event))
            self._auto_scroll_timer.start()
            event.acceptProposedAction()
        elif event.mimeData().hasFormat(MIME_LIST):
            self._set_drop_highlight(True)
            self._update_list_drop_indicator(event)
            event.acceptProposedAction()

    def _is_card_drag(self, event) -> bool:
        """会不会真的落在这列上（卡片拖拽 / 带本地文件的拖拽）

        不能只看 hasUrls()：拖一段文本或空 URL 列表同样会带着 urls 格式，
        但它落不下来——列会白白展开一次。
        """
        mime = event.mimeData()
        if mime.hasFormat(MIME_CARD) or mime.hasFormat(MIME_CARDS):
            return True
        return self._file_paths_cached(event) is not None

    def _file_paths_cached(self, event) -> list | None:
        """文件路径判定 + 同拖拽会话缓存（A-9）

        dragMove 以 60-125Hz 触发，每次对每个 URL 做一遍 Path.is_file()
        （syscall）：实测 3 URL 单次 ~0.013ms，60-125Hz 下每秒 0.8~1.7ms
        纯重复 syscall（外接盘上按 10ms/次算就是每秒秒级冻结）。同一
        拖拽会话的 QMimeData 对象不变，dragEnter 验证过的结果直接复用；
        会话结束（dragLeave/drop）清缓存。
        """
        mime = event.mimeData()
        cache = self._files_drag_cache
        if cache is not None and cache[0] is mime:
            return cache[1]
        result = self._file_paths_from(event)
        self._files_drag_cache = (mime, result)
        return result

    def _expand_for_drop(self) -> None:
        """卡片/文件拖到折叠列上：先展开再落点

        此前折叠列直接禁用拖放，理由是"拖进去落在隐藏卡之间会消失"。
        自动展开从根上消掉这个歧义：落点始终是用户看得见的卡片列表。
        """
        if self._collapsed:
            self.set_collapsed(False)

    @staticmethod
    def _file_paths_from(event) -> list | None:
        """拖拽数据里的本地文件路径（非文件拖拽返回 None）

        只认 file:// 的本地路径：拖进来的图片/文档/文件夹都算，但**过滤
        目录**——建一张挂着目录的卡没有意义（打开附件会变成打开资源管理器），
        且目录递归复制可能吞掉整棵子树。
        """
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        files = [p for p in paths if p and Path(p).is_file()]
        return files or None

    def dragMoveEvent(self, event) -> None:
        if self._file_paths_cached(event) is not None:
            event.acceptProposedAction()
            return
        if (event.mimeData().hasFormat(MIME_CARD)
                or event.mimeData().hasFormat(MIME_CARDS)):
            self._drag_hovering = True
            self._update_drop_indicator_at(self._column_y_from_event(event))
            if not self._auto_scroll_timer.isActive():
                self._auto_scroll_timer.start()
            event.acceptProposedAction()
        elif event.mimeData().hasFormat(MIME_LIST):
            self._update_list_drop_indicator(event)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._set_drop_highlight(False)
        self._drag_hovering = False
        self._auto_scroll_timer.stop()
        self._drop_mids = None   # 快照随拖拽结束作废（下次进入时重建）
        self._files_drag_cache = None
        self._hide_drop_indicator()
        self._hide_list_drop_indicator()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        paths = self._file_paths_cached(event)
        self._files_drag_cache = None   # 会话终点：缓存作废
        if paths is not None:
            self._set_drop_highlight(False)
            self.signal_files_dropped.emit(self._lst.id, paths)
            event.acceptProposedAction()
            return
        if mime.hasFormat(MIME_CARDS):
            # 多选成组拖动：一次搬走整组（顺序按看板顺序，落点为一个整体）
            self._drag_hovering = False
            self._auto_scroll_timer.stop()
            try:
                ids = json.loads(bytes(mime.data(MIME_CARDS)).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                ids = []
            index = self._drop_index_from_y(
                event.position().toPoint().y()
                + self.mapToGlobal(QPoint(0, 0)).y())
            self._drop_mids = None
            self._hide_drop_indicator()
            index = self._raw_index_from_visible(index)
            if ids:
                self.signal_cards_move.emit(ids, self._lst.id, index)
            event.acceptProposedAction()
            return
        if mime.hasFormat(MIME_CARD):
            self._drag_hovering = False
            self._auto_scroll_timer.stop()
            card_id = _decode_mime_id(mime, MIME_CARD)
            if not card_id:
                self._set_drop_highlight(False)
                self._hide_drop_indicator()
                event.acceptProposedAction()
                return
            # 落点计算仍用现快照（布局此刻未变），算完再作废
            index = self._drop_index_from_y(
                event.position().toPoint().y()
                + self.mapToGlobal(QPoint(0, 0)).y())
            self._drop_mids = None
            self._hide_drop_indicator()
            # 可见序 → raw 序：归档卡在插入点之前时保持落点不错位
            index = self._raw_index_from_visible(index)
            self.signal_card_move.emit(card_id, self._lst.id, index)
            event.acceptProposedAction()
            return
        if mime.hasFormat(MIME_LIST):
            self._set_drop_highlight(False)
            self._hide_list_drop_indicator()
            moved_id = _decode_mime_id(mime, MIME_LIST)
            if not moved_id:
                event.acceptProposedAction()
                return
            # 落点 x 相对本列中心：左半=插到本列前，右半=插到本列后
            insert_before = event.position().toPoint().x() < self.width() // 2
            self.signal_list_move.emit(moved_id, self._lst.id, insert_before)
            event.acceptProposedAction()


class AddCardButton(QPushButton):
    """添加卡片/列表按钮（样式由看板级样式表按 objectName 下发）

    variant="toolbar" 时用实心玻璃底（工具栏语境），默认是列尾的虚线占位框。
    """

    def __init__(self, text: str, parent=None, variant: str = ""):
        super().__init__(text, parent)
        self.setObjectName("addBoardBtn")
        self.setCursor(Qt.PointingHandCursor)
        if variant:
            self.setProperty("variant", variant)

    def reapply(self) -> None:
        """配色由看板级样式表统一下发，此处仅触发重绘"""
        self.update()


class _CardDropButton(QPushButton):
    """可接收卡片拖放的工具栏按钮（拖到按钮上 = 对该卡执行按钮的动作）

    "拖卡片到「归档」= 归档、拖到「今日」= 加入今日"把最常用的两个归类
    动作变成一次拖拽；此前必须先拖回列表、再右键、再选菜单项。
    落点高亮用动态属性驱动 QSS（同一按钮在拖拽中会反复进出，重设样式表
    会让按钮与其文字反复 re-polish）。
    """

    signal_cards_dropped = Signal(list)   # card_ids

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setAcceptDrops(True)

    @staticmethod
    def _ids_from(event) -> list:
        mime = event.mimeData()
        if mime.hasFormat(MIME_CARDS):
            try:
                ids = json.loads(bytes(mime.data(MIME_CARDS)).decode("utf-8"))
                return [str(i) for i in ids] if isinstance(ids, list) else []
            except (ValueError, UnicodeDecodeError):
                return []
        if mime.hasFormat(MIME_CARD):
            card_id = _decode_mime_id(mime, MIME_CARD)
            return [card_id] if card_id else []
        return []

    def dragEnterEvent(self, event) -> None:
        if self._ids_from(event):
            _set_prop(self, "dropTarget", True)
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if self._ids_from(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        _set_prop(self, "dropTarget", False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        ids = self._ids_from(event)
        _set_prop(self, "dropTarget", False)
        if not ids:
            return
        event.acceptProposedAction()
        self.signal_cards_dropped.emit(ids)


class _ListsHost(QWidget):
    """看板列表区承载：整列拖到列尾空白 = 移到最末

    此前列拖拽只能落在某个目标列上（左/右半判定前后），想移到最后一列
    必须精确拖到末列右半；承载区接受 MIME_LIST 后，尾部空白即"追加到
    末尾"落点，悬停时由 BoardView 在末列右侧显示插入指示条。
    """

    signal_drop_after_last = Signal(str)   # moved_list_id
    signal_tail_hover = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_LIST):
            self.signal_tail_hover.emit()
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_LIST):
            self.signal_tail_hover.emit()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        p = self.parent()
        from app.views.board_view import BoardView   # 延迟：模块级会成环
        while p is not None and not isinstance(p, BoardView):
            p = p.parent()
        if isinstance(p, BoardView):
            p.hide_list_drop_indicator()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_LIST):
            moved = bytes(event.mimeData().data(MIME_LIST)).decode("utf-8")
            self.signal_drop_after_last.emit(moved)
            event.acceptProposedAction()


