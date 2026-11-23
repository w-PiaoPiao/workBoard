# -*- coding: utf-8 -*-
"""看板卡片控件（自 board_view.py 纯移动拆出，A-4/4.1）

CardWidget：卡片自绘（标签色条/完成态/选中态）、右键快捷菜单、成组拖影；
_fmt_due / _fmt_fund_* 等 tooltip 格式化与 _PRIORITY_TONES 语义色一并随行。

运行时才需要 ListColumn / BoardView 类型（父链 isinstance），放函数内
延迟 import——模块级 import 会与 board_view 成环。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QGuiApplication,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config import AppConfig
from app.i18n import label_display, priority_name, repeat_display, tr
from app.models.board import (
    Card,
    FUND_KIND_LABELS,
    is_done_list_title,
)
from app.views import motion, tokens
from app.views.board_common import (
    MIME_CARD,
    MIME_CARDS,
    _MAX_WIDGET_H,
    _clear_layout_recursive,
    _popup_menu,
    _set_prop,
)
from app.views.board_qss import (
    _BADGE_TONE_COLORS,
    badge_content,
)
from app.views.theme import AppTheme, to_qcolor
from app.views.notes_popover import (
    hide_notes_popover,
    notes_pinned_for,
    notes_popover,
    notes_popover_anchored_to,
)



# 优先级徽标语义色：P1 红 / P2 橙 / P3 中性灰。
# P3 此前取 accent（皮肤强调色），但 accent 在 warm / brutal 等皮肤里
# 本身就是红粉色，和 P1 的 danger 撞成同一种颜色（截图里两个徽标分不出
# 高低）。低优先级本来也该弱化：红→橙→灰 严重度递减，且中性色不随皮肤
# 强调色漂移，10 份色表里都不会再和 P1 同色。
_PRIORITY_TONES = {1: "danger", 2: "warning", 3: "text_secondary"}

# 工作目录 / 附件徽章的识别走 meta_items 的 kind 字段（"workdir"/"attach"），
# 显示文本经 tr()——识别与显示解耦后英文界面不再显示中文徽章




if TYPE_CHECKING:   # 仅类型检查：运行时父链 isinstance 用函数内延迟导入防成环
    from app.views.list_column import ListColumn


def _fmt_due(due: str) -> tuple[str, bool]:
    """截止日期 → (显示文本, 是否已过期)"""
    try:
        d = date.fromisoformat(due)
    except ValueError:
        return due, False
    today = date.today()
    diff = (d - today).days
    if diff < 0:
        return f"{tr('已逾期')} {d.month}/{d.day}", True
    if diff == 0:
        return tr("今天截止"), True
    if diff == 1:
        return tr("明天截止"), False
    return f"{d.month}/{d.day}", False


def _fmt_due_plain(due: str) -> str:
    """截止日期 → 纯日期文本（已完成列专用：只报时限，不报逾期）

    已完成列里的卡片已经收尾，再用红色「已逾期 N/M」催一遍是噪音；
    这里只把日期本身显示出来。拖出该列后由列重建恢复 _fmt_due 的
    逾期/今天/明天文案与配色。
    """
    try:
        d = date.fromisoformat(due)
    except ValueError:
        return due
    return f"{d.month}/{d.day}"


# 视为「已完成」列的列表标题判定见 models.board.is_done_list_title：
# 看板列可自由改名，没有"完成列"这个持久化字段；产品口径是**按列名判定**：
# 卡片在「已完成」/「Done」列里就不再展示逾期，拖出该列立即恢复。
# 拖拽语义（拖入即完成 / 拖出即恢复）由控制器复用同一判定，避免两处口径漂移。
def _is_done_list(title: str) -> bool:
    """列表标题是否视为「已完成」列"""
    return is_done_list_title(title)


def _fund_deadline_name(limit: int) -> str:
    """期限天数 → 徽标短名（14 天 = 2周期限，30 天 = 30日期限）"""
    return tr("2周期限") if limit == 14 else tr("30日期限")


def _fmt_fund_deadline(card: Card) -> tuple[str, str] | None:
    """资金卡期限徽标 → (文本, 主题色键)；未启用/未设启动日期返回 None

    取下一道未到期期限显示日期；当天红色；已逾期显示超期天数（红色），
    两道都过期时取最后一道（30日期限）。
    """
    nd = card.fund_next_deadline(date.today())
    if nd is None:
        return None
    d, delta, limit = nd
    name = _fund_deadline_name(limit)
    if delta < 0:
        return f"{name}{tr('超 {n} 天').format(n=-delta)}", "danger"
    if delta == 0:
        return f"{name}{tr('今天到期')}", "danger"
    return f"{name} {d.month}/{d.day}", "accent"


def _fmt_fund_role(card: Card) -> str:
    """资金卡角色徽标：牵头·常务会 / 牵头·分管 / 牵头·财政 / 配合"""
    fund = card.fund or {}
    if fund.get("role") == "lead":
        kind = FUND_KIND_LABELS.get(fund.get("kind"), "")
        return f"{tr('牵头')}·{tr(kind)}" if kind else tr("牵头")
    return tr("配合")


def _fmt_fund_steps_line(card: Card) -> str:
    """tooltip 用的一行流程摘要：进度 + 当前环节（全完显示已完成）"""
    if (card.fund or {}).get("role") != "lead":
        # 配合分配不监视环节（steps 可能残留，展示层按角色屏蔽）
        return tr("资金分配监视（配合）：仅 2 次期限提醒")
    done, total = card.fund_progress()
    if not total:
        return tr("资金分配监视：未配置环节")
    head = tr("资金分配流程 {done}/{total}").format(done=done, total=total)
    cur = card.fund_current_step()
    if cur is None:
        return f"{head} · {tr('全部环节已完成')}"
    return f"{head} · {tr('当前：{name}').format(name=cur['name'])}"


class CardWidget(QFrame):
    """看板卡片"""

    signal_edit_requested = Signal(object)      # card
    signal_done_toggled = Signal(str, bool)     # card_id, done
    signal_delete_requested = Signal(str)       # card_id
    signal_card_pomo = Signal(str)              # card_id
    signal_card_archive = Signal(str)           # card_id
    signal_card_star = Signal(str)              # card_id（星标 toggle）
    signal_card_workdir_open = Signal(str)      # card_id（打开工作目录）
    signal_card_workdir_set = Signal(str)       # card_id（右键快捷设置目录）
    signal_card_duplicate = Signal(str)         # card_id（复制卡片）
    signal_card_attachment_open = Signal(str)   # card_id（打开首个附件）
    signal_label_clicked = Signal(str)          # label key（点色条过滤）
    signal_card_ctrl_clicked = Signal(str)      # card_id（Ctrl/Cmd+单击 多选）
    signal_card_shift_clicked = Signal(str)     # card_id（Shift+单击 范围多选）
    signal_drag_blocked = Signal()              # 过滤态下拖拽被拒（提示入口）
    signal_card_priority = Signal(str, int)     # card_id, priority（0=无 1=高 2=中 3=低）
    signal_card_due_set = Signal(str, str)      # card_id, ISO 日期（""=清除截止日）
    signal_card_move_to = Signal(str, str)      # card_id, target_list_id
    signal_card_save_template = Signal(str)     # card_id（另存为模板）

    # 标签色条前景色按 hex 字符串缓存：QColor(十六进制解析) 每帧每条
    # 纯重复，key 数量有限（LABEL_COLORS 的 fg 值域）；主题切换换 key 自动生效
    _label_fg_cache: dict[str, QColor] = {}

    def __init__(self, card: Card, parent=None,
                 in_done_column: bool = False):
        super().__init__(parent)
        self._card = card
        # 是否位于「已完成」列：决定截止徽标是报逾期还是只报日期。
        # 由 ListColumn 在建卡/刷新时下发（列标题判定见 _is_done_list）；
        # 卡片在列间拖动时目标列会新建控件，天然带上新列的取值。
        self._in_done_column = bool(in_done_column)
        self._drag_start = QPoint()
        self._pressing = False
        self._hovered = False
        self._selected = False
        self._tooltip_backup: str | None = None   # 悬停备注徽章期间暂存卡片 tooltip
        self._meta_items_cache: list = []          # (文本, 色键, 是否备注) 供 tooltip 汇总
        self._delete_btn: QPushButton | None = None
        self._title_label: QLabel | None = None
        self._meta_badges: list[tuple[QLabel, str]] = []
        self._notes_badge: QLabel | None = None    # "≡ 有备注"徽章（悬停弹备注预览）
        self._more_badge: QLabel | None = None     # 装不下的徽章用 "…" 提示
        self._workdir_badge: QLabel | None = None  # 工作目录徽章（点击打开）
        self._attach_badge: QLabel | None = None   # 附件徽章（点击打开首个）
        self._fit_state: tuple = ()                # 徽章显示组合缓存（避免重复重排）
        self._fit_width: int | None = None         # 上次徽章取舍时的卡片宽度
        self._fingerprint: tuple = ()
        self._clip_path: QPainterPath | None = None   # 色条裁剪路径（按尺寸+圆角缓存）
        self._clip_size: tuple[int, int, int] = ()
        self._focusing_id: str | None = None    # 当前正在专注的卡片 id
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_card_menu)
        self.setCursor(Qt.PointingHandCursor)
        # 可聚焦：方向键导航 / Return 编辑 / 空格切换完成的入口（Tab 亦可遍历）
        self.setFocusPolicy(Qt.StrongFocus)
        self.rebuild()

    def set_focusing(self, card_id: str | None) -> None:
        self._focusing_id = card_id

    def set_in_done_column(self, in_done_column: bool) -> None:
        """所在列是否变成「已完成」列；变化时重建截止徽标

        卡片控件按 id 在列内复用，列改名（如「待办」→「已完成」）不会
        重建控件，必须由列显式下发这个状态，否则徽标会停在旧的逾期文案。
        同列内没有改名时是 O(1) 短路，不影响勾选/编辑这类高频刷新。
        """
        in_done_column = bool(in_done_column)
        if in_done_column == self._in_done_column:
            return
        self._in_done_column = in_done_column
        self.rebuild()

    def set_selected(self, selected: bool) -> None:
        """批量多选高亮（动态属性驱动 QSS 边框，不重建子树）"""
        if self._selected == selected:
            return
        self._selected = selected
        _set_prop(self, "selected", bool(selected))

    # ── 右键快捷编辑子菜单（优先级 / 截止日期 / 移动到列表）──

    def _add_priority_menu(self, menu: QMenu, choices: dict) -> None:
        """优先级子菜单：当前值打勾；选中项由调用方按 action 查表派发"""
        sub = menu.addMenu(tr("优先级"))
        for value in (0, 1, 2, 3):
            name = (tr("无") if value == 0
                    else tr("{mark} {name}").format(
                        mark=AppConfig.PRIORITY_MARKS[value],
                        name=priority_name(value)))
            act = sub.addAction(name)
            act.setCheckable(True)
            act.setChecked(self._card.priority == value)
            choices[act] = ("priority", value)

    def _add_due_menu(self, menu: QMenu, choices: dict) -> None:
        """截止日期子菜单：常用相对日期 + 清除

        任意日期仍走编辑对话框（Enter/单击卡片）——快捷菜单只收编
        "今天/明天/下周"这类无需看日历的高频改期。
        """
        sub = menu.addMenu(tr("截止日期"))
        today = date.today()
        presets = [
            (tr("今天"), today),
            (tr("明天"), today + timedelta(days=1)),
            (tr("后天"), today + timedelta(days=2)),
            (tr("下周一"), today + timedelta(days=7 - today.weekday())),
            (tr("一周后"), today + timedelta(days=7)),
        ]
        current = self._card.due_date or ""
        for label, day in presets:
            iso = day.isoformat()
            act = sub.addAction(label)
            act.setCheckable(True)
            act.setChecked(current == iso)
            choices[act] = ("due", iso)
        if current:
            sub.addSeparator()
            act_clear = sub.addAction(tr("清除日期"))
            choices[act_clear] = ("due", "")

    def _add_move_menu(self, menu: QMenu, choices: dict) -> None:
        """移动到列表子菜单：列出本卡之外的全部列表（目标列顶部落位）"""
        bv = self._board_view()
        col = self._owning_column()
        if bv is None or col is None:
            return
        others = [(lid, title) for lid, title in bv.list_choices()
                  if lid != col.list_id()]
        if not others:
            return
        sub = menu.addMenu(tr("移动到列表"))
        fm = sub.fontMetrics()
        for lid, title in others:
            act = sub.addAction(fm.elidedText(title, Qt.ElideRight, 200))
            choices[act] = ("move_to", lid)

    def _show_card_menu(self, pos) -> None:
        menu = QMenu(self)
        # 子菜单选项按 action 查表派发：exec 返回的就是被触发的那个 QAction
        choices: dict = {}
        # 今日聚焦开关放首位：星标是"加入今日"的唯一入口，此前必须打开
        # 编辑对话框才能勾选，是规划链路上最贵的操作
        act_star = menu.addAction(
            tr("移出今日") if self._card.starred else tr("加入今日"))
        # 卡片标题前的勾选框移除后，右键是鼠标侧的一键完成/恢复入口
        # （空格键与批量操作栏"切换完成"保留给键盘/多选路径）
        act_done = menu.addAction(
            tr("标记为未完成") if self._card.done else tr("标记为已完成"))
        menu.addSeparator()
        # 高频字段的快捷编辑：优先级/截止/换列此前一律"打开对话框→改→
        # 保存"三步走，是日常整理看板最费步数的路径
        self._add_priority_menu(menu, choices)
        self._add_due_menu(menu, choices)
        self._add_move_menu(menu, choices)
        menu.addSeparator()
        # 工作目录：有目录先给"打开"，设置项无目录也提供（含更改语义，
        # 清除走编辑对话框）
        act_workdir_open = (menu.addAction(tr("打开工作目录"))
                            if self._card.workdir else None)
        act_workdir_set = menu.addAction(tr("设置工作目录…"))
        act_attach_open = (menu.addAction(tr("打开附件"))
                           if self._card.attachments else None)
        menu.addSeparator()
        if self._card.id == self._focusing_id:
            act_pomo = menu.addAction(tr("停止专注"))
        else:
            act_pomo = menu.addAction(tr("开始专注 25 分钟"))
        menu.addSeparator()
        act_duplicate = menu.addAction(tr("复制卡片"))
        act_save_tpl = menu.addAction(tr("另存为模板…"))
        act_archive = menu.addAction(tr("归档"))
        # 删除也放进右键菜单：此前只有"归档"，而 ✕ 只在悬停时出现，
        # 于是"删掉这张卡"在鼠标路径上也得先悬停再瞄准一个小按钮。
        # 放在归档之后并靠分隔线隔开，避免误点（删除有撤销兜底）。
        menu.addSeparator()
        act_delete = menu.addAction(tr("删除卡片"))
        chosen = _popup_menu(menu, self.mapToGlobal(pos))
        menu.deleteLater()   # exec 返回即弃用：挂在卡片控件上会随卡片累积
        card_id = self._card.id
        kind_value = choices.get(chosen)
        if kind_value is not None:
            kind, value = kind_value
            if kind == "priority":
                self.signal_card_priority.emit(card_id, value)
            elif kind == "due":
                self.signal_card_due_set.emit(card_id, value)
            elif kind == "move_to":
                self.signal_card_move_to.emit(card_id, value)
            return
        if chosen is act_star:
            self.signal_card_star.emit(card_id)
        elif chosen is act_done:
            self.signal_done_toggled.emit(card_id, not self._card.done)
        elif act_workdir_open is not None and chosen is act_workdir_open:
            self.signal_card_workdir_open.emit(card_id)
        elif chosen is act_workdir_set:
            self.signal_card_workdir_set.emit(card_id)
        elif act_attach_open is not None and chosen is act_attach_open:
            self.signal_card_attachment_open.emit(card_id)
        elif chosen is act_pomo:
            self.signal_card_pomo.emit(card_id)
        elif chosen is act_duplicate:
            self.signal_card_duplicate.emit(card_id)
        elif chosen is act_save_tpl:
            self.signal_card_save_template.emit(card_id)
        elif chosen is act_archive:
            self.signal_card_archive.emit(card_id)
        elif chosen is act_delete:
            self.signal_delete_requested.emit(card_id)

    def card(self) -> Card:
        return self._card

    def minimumSizeHint(self):
        """最小宽度不吃徽章行：QLabel 的最小宽=文本宽，若把徽章算进来，
        "P1+逾期+重复+备注+番茄"这类组合会把卡片撑到 316px，而列内可视宽
        只有 258px——列横向滚动条是关闭的，超出部分直接被裁掉。
        宽度由列视图给足，显示哪几个徽章交给 _fit_meta_badges 按实宽取舍。
        """
        base = super().minimumSizeHint()
        return QSize(0, base.height())

    def update_from_model(self, card: Card) -> None:
        """增量刷新：重指向模型对象；内容指纹未变则跳过重建"""
        self._card = card
        changed = self._fingerprint != self._content_fingerprint()
        # 备注正文在指纹内：固定/悬停预览只在"本卡内容真的变了"时收起
        # ——全板 refresh 里别的卡的变更（勾选/拖动）不再把用户正在读
        # 的浮层闪掉；本卡备注被编辑时正文指纹变化，旧文本预览随之收起
        if changed and (notes_pinned_for(card.id)
                        or notes_popover_anchored_to(self._notes_badge)):
            notes_popover().hide_now()
        if changed:
            self.rebuild()

    def _content_fingerprint(self) -> tuple:
        """卡片内容指纹，用于跳过未变化卡片的重建

        必须覆盖 rebuild() 实际渲染的每个字段：遗漏字段曾让优先级/重复/
        番茄数变化时不重建，卡片一直显示旧徽章，直到其他字段变化才连带
        刷新。tests/test_board_view.py 有字段覆盖断言兜底。

        "今天"同样在渲染字段之列：截止徽标是「今天截止 / 明天截止 /
        已逾期 9/20」这类相对文案，只认 due_date 的话，跨天后任何一次
        refresh 都会被指纹短路，徽标停在昨天的文案，直到进程重启才纠正
        （本应用常驻托盘，开着过夜是常态）。无日期卡片用 0 占位，跨天
        不会连带重建全板。
        """
        c = self._card
        # 首项是皮肤 key：徽章文本随皮肤形态变化（text 形态带前缀符号），
        # 指纹漏了它，切皮肤后 refresh 会认为"内容没变"而不重建徽章。
        return (AppTheme.skin(),
                c.title, c.done, c.due_date,
                date.today().toordinal() if (c.due_date or c.fund) else 0,
                c.notes or "", bool(c.workdir),
                tuple(c.labels), c.priority, c.repeat, c.pomodoros,
                tuple((it.get("text"), bool(it.get("done")))
                      for it in c.checklist),
                len(c.attachments),
                # 资金分配监视：期限徽标同样是相对文案（超 N 天），跨天须重建
                (c.fund["role"], c.fund["kind"], c.fund.get("start_date"),
                 tuple((s.get("name"), bool(s.get("done")), s.get("date"))
                       for s in c.fund.get("steps", [])))
                if c.fund else None)

    def reapply_style(self) -> None:
        """主题/皮肤切换后同步卡片内部状态，不重建子控件（保留悬停状态）

        配色由看板级样式表统一下发（见 _board_qss），这里只处理与配色无关
        的状态：删除按钮显隐与标题完成态。

        色条裁剪路径按 (尺寸, 圆角) 缓存——皮肤会改卡片圆角，这里一并清掉，
        否则方角皮肤下色条端头仍是圆的。
        """
        self._clip_path = None
        self._clip_size = ()
        self._revalidate_hover()   # 按光标实际位置复核，顺带清掉残留悬停态
        self._style_title()

    def _style_title(self) -> None:
        """标题完成态：动态属性驱动 QSS 选择器（[done="true"]）

        完成态用 text_secondary（而非更浅的 disabled），保证白卡上
        文字仍可读（对比度 ≥ 4.5:1）。**不打删除线**是产品口径：QSS 的
        text-decoration 其实能划掉标题（实测会落到字体上，旧规则确实划线，
        用户要求去掉），完成态的显式载体改为 meta 行的「已完成」徽章
        （见 rebuild）。
        """
        if self._title_label is None:
            return
        _set_prop(self._title_label, "done", bool(self._card.done))

    # ── 构建 UI ───────────────────────────────────────────

    def _sync_accessible_name(self) -> None:
        """登记卡片可读名（屏幕阅读器）

        卡片是 StrongFocus 的键盘导航核心，但自绘控件对屏幕阅读器是
        不透明黑盒；accessibleName 用"标题+关键状态"一句话描述。
        rebuild 与每次刷新都会调。
        """
        c = self._card
        states = []
        if c.done:
            states.append(tr("已完成"))
        if c.due_date:
            states.append(c.due_date)
        if c.priority:
            states.append(AppConfig.PRIORITY_MARKS.get(c.priority, ""))
        name = c.title + (("（" + "，".join(states) + "）") if states else "")
        self.setAccessibleName(name)

    def rebuild(self) -> None:
        # 清空旧布局：递归清空并让旧子件立刻脱离卡片，
        # 否则子布局里的控件会变成孤儿继续叠加渲染
        old = self.layout()
        if old is not None:
            _clear_layout_recursive(old)
            QWidget().setLayout(old)  # type: ignore[arg-type]

        # 绝对定位的删除按钮不在布局里，需显式销毁，避免重复 rebuild 时叠加残留
        if self._delete_btn is not None:
            self._delete_btn.setParent(None)
            self._delete_btn.deleteLater()

        self._title_label = None
        self._meta_badges = []
        self._notes_badge = None
        self._workdir_badge = None
        self._attach_badge = None
        self._more_badge = None
        self._fit_state = ()
        self._fit_width = None   # 徽章重建后宽度取舍必须重算

        self._sync_accessible_name()

        card = self._card
        # 配色统一由 BoardView 的整块样式表下发（#cardFrame 等选择器），
        # 此处只登记 objectName / 动态属性，不再设局部样式表
        self.setObjectName("cardFrame")

        root = QVBoxLayout(self)
        # 左缘标签色条（paintEvent 绘制）：每条 4px，最多 4 条；留出横向空间不与标题重叠
        stripe_n = min(len(card.labels), 4)
        root.setContentsMargins(max(10, stripe_n * 4 + 7), 8, 10, 8)
        root.setSpacing(6)

        # 标题（不再带勾选框：完成状态改由「拖入/拖出已完成列」、右键菜单
        # 与空格键切换——卡片标题前只留干净的阅读起点）
        title = QLabel(card.title)
        title.setObjectName("cardTitle")
        title.setWordWrap(True)
        # 标题来自速记/Trello/MD/CSV 导入直通，以 "<" 开头时 QLabel 默认
        # 按富文本渲染：吞字/加粗/伪链接（E-04，与备注/清单同一防线）
        title.setTextFormat(Qt.PlainText)
        self._title_label = title
        self._style_title()
        root.addWidget(title)

        # 右上角删除按钮：仅作 child 绝对定位（不占布局，不挤压标题），悬停卡片才出现
        self._delete_btn = QPushButton("✕", self)
        self._delete_btn.setObjectName("cardDeleteBtn")
        self._delete_btn.setFixedSize(AppConfig.CARD_DELETE_BTN_H,
                                      AppConfig.CARD_DELETE_BTN_H)
        self._delete_btn.setCursor(Qt.PointingHandCursor)
        self._delete_btn.setToolTip(tr("删除卡片"))
        self._delete_btn.clicked.connect(
            lambda: self.signal_delete_requested.emit(self._card.id))
        # ✕ 是子控件：光标停在它上面时父卡的 Leave 会故意留住按钮（见
        # leaveEvent），之后若没有父卡 Leave 再来收尾，按钮就永久留在卡上；
        # 让 ✕ 自己的 Leave 兜底复核（事件过滤器）
        self._delete_btn.installEventFilter(self)
        self._delete_btn.hide()

        # 底部信息行（截止日期 / 备注图标）
        meta_items: list[tuple[str, str, bool]] = []    # (文本, 主题色键, 是否备注徽章)
        self._meta_items_cache = meta_items
        if card.done:
            # 完成态的显式载体：标题转次要色（[done="true"]）之外，再用
            # 既有 QSS 徽章系统加一枚 success 色「已完成」徽章——跨皮肤
            # 稳定，且不靠删除线（产品明确不要划线，见 _style_title）。
            # 放在首位：对完成卡它比优先级/日期更核心，且 4 枚上限截断时
            # 不该被挤掉
            meta_items.append((tr("已完成"), "success", False))
        if card.priority:
            mark = AppConfig.PRIORITY_MARKS.get(card.priority, "")
            if mark:
                meta_items.append(
                    (mark,
                     _PRIORITY_TONES.get(card.priority, "text_secondary"),
                     False))
        # 资金分配监视徽标（期限最关键，放在普通截止之前防 4 枚上限截断）
        if card.fund:
            fund_dl = _fmt_fund_deadline(card)
            if fund_dl is not None:
                meta_items.append((fund_dl[0], fund_dl[1], False))
            meta_items.append((_fmt_fund_role(card), "accent", False))
            # 进度徽标仅牵头卡展示（配合分配不监视环节，steps 残留不算数）
            if card.fund.get("role") == "lead":
                f_done, f_total = card.fund_progress()
                if f_total:
                    meta_items.append(
                        (f"{f_done}/{f_total}",
                         "success" if f_done == f_total else "accent", False))
        if card.due_date:
            if self._in_done_column:
                # 已完成列：时限直接显示日期，不再标红、不再写「已逾期」。
                # 拖出该列（目标列新建控件，_in_done_column=False）即恢复
                # _fmt_due 的逾期文案与告警色。
                meta_items.append((_fmt_due_plain(card.due_date),
                                   "text_secondary", False))
            else:
                text, overdue = _fmt_due(card.due_date)
                meta_items.append(
                    (text, "danger" if overdue else "accent", False))
        if card.repeat != "never":
            meta_items.append((repeat_display(card.repeat),
                               "text_secondary", False))
        if card.checklist:
            done, total = card.checklist_progress()
            # 全部勾完转 success 色：一眼可辨"只差归档/收尾"
            meta_items.append((f"{done}/{total}",
                               "success" if done == total else "accent",
                               False))
        if card.attachments:
            n = len(card.attachments)
            attach_txt = tr("附件")
            meta_items.append((attach_txt if n == 1
                               else tr("附件") + f" ×{n}",
                               "text_secondary", "attach"))
        if card.notes:
            meta_items.append((tr("有备注"), "text_secondary", "notes"))
        if card.pomodoros:
            meta_items.append((tr("番茄 ×{n}").format(n=card.pomodoros),
                               "text_secondary", False))
        if card.workdir:
            # 占位文本，真实路径放 tooltip；有目录才显示，点击打开
            meta_items.append((tr("工作目录"), "text_secondary", "workdir"))

        if meta_items:
            meta_row = QHBoxLayout()
            meta_row.setSpacing(6)

            # 皮肤决定徽章形态：text 形态把前缀符号写进文本（QSS 的 ::text
            # 在 Qt 里不生效，只能落到 label 上）；bar 形态左侧留 6px 给
            # paintEvent 画的 2×10 色标——不留的话色标会压住字。
            badge_sh = AppTheme.shape()
            badge_pad_left = 6 if badge_sh.get("badge_style") == "bar" else 0

            def make_badge(text: str, tone: str) -> QLabel:
                # tone 动态属性 → QSS 属性选择器（配色随主题，见 _board_qss）
                badge = QLabel(badge_content(text, tone, badge_sh))
                badge.setObjectName("cardBadge")
                badge.setProperty("tone", tone)
                if badge_pad_left:
                    badge.setContentsMargins(badge_pad_left, 0, 0, 0)
                self._meta_badges.append((badge, tone))
                return badge

            # 全部徽章先建出来，实际显示几个由 _fit_meta_badges() 按卡片
            # 真实宽度决定（"P1+逾期+重复+备注"最坏组合约 281px，已超出
            # 列内可用宽约 229px，写死数量仍会溢出裁切）
            for text, key, kind in meta_items:
                badge = make_badge(text, key)
                if kind == "notes":
                    # 备注徽章：悬停弹备注全文预览，点击固定展示（本卡事件过滤处理）
                    # 不设原生 tooltip：悬停约 700ms 后系统会再弹一个提示窗压在
                    # 自绘浮层上造成双重叠字；「点击固定」提示在浮层内呈现
                    self._notes_badge = badge
                    badge.setCursor(Qt.PointingHandCursor)
                    # D-7 键盘路径：Tab 到徽章，Enter/Space 切换固定浮层
                    #（同键再按收起，与鼠标点击同一闭环）；读屏名标明用途
                    badge.setFocusPolicy(Qt.StrongFocus)
                    badge.setAccessibleName(tr("查看备注"))
                    badge.installEventFilter(self)
                elif kind == "workdir":
                    # 工作目录徽章：点击打开目录；完整路径走原生 tooltip
                    # （只拦截 press，Enter/Leave 放行，tooltip 正常弹出）
                    self._workdir_badge = badge
                    badge.setCursor(Qt.PointingHandCursor)
                    badge.setToolTip(card.workdir)
                    badge.installEventFilter(self)
                elif kind == "attach":
                    # 附件徽章：点击打开首个附件；全部附件名走 tooltip
                    self._attach_badge = badge
                    badge.setCursor(Qt.PointingHandCursor)
                    badge.setToolTip(
                        "\n".join(a.get("name", "") for a in card.attachments))
                    badge.installEventFilter(self)
                meta_row.addWidget(badge)
            # 折叠指示：装不下的徽章数用 "…" 提示。不进 _meta_badges
            # （它是"真实徽章"清单，备注预览/语义色断言都按它遍历）
            self._more_badge = QLabel("…")
            self._more_badge.setObjectName("cardBadge")
            self._more_badge.setProperty("tone", "text_secondary")
            self._more_badge.setVisible(False)
            meta_row.addWidget(self._more_badge)
            meta_row.addStretch(1)
            root.addLayout(meta_row)
        self._fit_meta_badges()
        # 悬停卡片即可看到全部元信息（含被 "…" 折叠的徽章）
        self._sync_tooltip()

        # 底部弹性：防止上面的控件（如徽章）被布局纵向拉伸满整个卡片
        root.addStretch(1)

        self._fingerprint = self._content_fingerprint()
        # 重建后删除按钮默认隐藏；光标确实还压在本卡上才恢复显示。
        # 这里刻意不信 _hovered：漏投递的 Leave 会让它长期为 True，而每次
        # 重建（数据变更/过滤/语言切换）都把它当权威重新 show() 一次——
        # 一次漏投递就会被放大成"永远不消失"。underMouse() 是当下事实，
        # 且光标在 ✕ 上时祖先链同样标记为在鼠标下，按钮不会闪。
        if self._delete_btn is not None and self.underMouse():
            self._hovered = True
            self._delete_btn.show()
            self._delete_btn.raise_()
        else:
            self._clear_hover()   # 一并解除看板跟踪，保持"✕ 可见 ⟹ 被跟踪"

    def paintEvent(self, event) -> None:
        """自绘层：左缘标签色条（贴卡片左缘、不占布局行）

        硬投影不在这里画：卡片是 QFrame，**任何** QSS 背景都会让
        QFrame::paintEvent 重画整个矩形，先画的投影一定被盖掉；而给卡片
        单独 setStyleSheet 又会和看板级样式表打架（实测卡片整块变黑）。
        投影统一由 BoardView 按卡片几何补画（见 BoardView._paint_hard_shadows）。
        """
        super().paintEvent(event)
        labels = self._card.labels[:4]
        if labels:
            self._paint_label_stripe(labels)

    def _paint_label_stripe(self, labels: list) -> None:
        """左缘标签色条（皮肤决定是否用圆角裁剪与条宽）"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # 裁剪到圆角轮廓内，色条端头跟随卡片圆角；
        # 路径按 (尺寸, 圆角) 缓存：hover 边框变色触发整卡重绘时免逐次重建
        size = (self.width(), self.height(), tokens.radius("card"))
        clip = self._clip_path
        if clip is None or self._clip_size != size:
            clip = QPainterPath()
            clip.addRoundedRect(1, 1, size[0] - 2, size[1] - 2,
                                size[2], size[2])
            self._clip_path = clip
            self._clip_size = size
        painter.setClipPath(clip)
        x = 1.0
        for key in labels:
            # 用标签的饱和前景色（fg）而非浅底色，保证色条醒目；
            # 深浅主题下同一饱和色都清晰
            _, fg = AppTheme.label_style(key)
            color = self._label_fg_cache.get(fg)
            if color is None:
                color = QColor(fg)
                self._label_fg_cache[fg] = color
            painter.fillRect(QRectF(x, 0, 4, self.height()), color)
            x += 4.0
        painter.end()

    def _fit_meta_badges(self) -> None:
        """按卡片真实宽度决定显示哪几个徽章，装不下折成 "…"

        写死"最多 4 个"不够：最坏组合（P1 + 逾期 + 重复 + 备注）实测约
        281px，超出列内可用宽（272 列宽下卡片约 254px，去掉色条/内边距
        约 229px），徽章会顶破卡片右缘被裁。这里按实际宽度取舍，
        窗口/列宽变化后由 resizeEvent 重新计算。
        """
        if self._more_badge is None:
            return
        # 宽度未变直接跳过：窗口缩放时每帧每卡都进来（resizeEvent 驱动），
        # 最贵的 sizeHint 计算必须挡在短路之前，否则徽章文本不变也每帧
        # 对全部徽章做 fontMetrics 查询；rebuild 会重置 _fit_width
        if self.width() == self._fit_width:
            return
        m = self.layout().contentsMargins() if self.layout() is not None else None
        avail = self.width() - (m.left() + m.right() if m is not None else 0) \
            - self.frameWidth() * 2
        if avail <= 0:      # 尚未布局（新建卡片），宽度确定后由 resizeEvent 补算
            return
        spacing = 6
        widths = [b.sizeHint().width() for b, _ in self._meta_badges]
        n = len(widths)

        def total(k: int) -> int:
            return sum(widths[:k]) + spacing * max(0, k - 1)

        cap = AppConfig.CARD_META_BADGE_MAX
        if n <= cap and total(n) <= avail:
            visible, more = n, False
        else:
            ellipsis_w = self._more_badge.sizeHint().width()
            visible = 0
            for k in range(min(n, cap), 0, -1):
                if total(k) + spacing + ellipsis_w <= avail:
                    visible = k
                    break
            more = visible < n

        state = (visible, more)
        self._fit_width = self.width()
        if state == self._fit_state:
            return
        self._fit_state = state
        for i, (badge, _tone) in enumerate(self._meta_badges):
            badge.setVisible(i < visible)
        self._more_badge.setVisible(more)

    def resizeEvent(self, event) -> None:
        """跟随卡片把删除按钮钉在右上角；顺带按新宽度重排徽章"""
        super().resizeEvent(event)
        if self._delete_btn is not None:
            self._delete_btn.move(
                self.width() - self._delete_btn.width() - 6, 6)
        self._fit_meta_badges()

    # ── 备注悬浮预览 ──────────────────────────────────────

    def _sync_tooltip(self) -> None:
        """卡片 tooltip = 标签 + 全部元徽章逐行汇总

        徽章装不下时折成 "…"，被折叠的可能是逾期日期这类关键信息；
        悬停即可看全量，不再依赖卡片宽度是否装得下。
        """
        parts: list[str] = []
        if self._card.labels:
            names = [label_display(k) for k in self._card.labels]
            parts.append(tr("标签：") + tr("、").join(names))
        # 备注徽章的文案（"≡ 有备注"）不进 tooltip：它说的正是"这卡有备注"，
        # 而 tooltip 的职责是补徽章装不下的信息，复述一遍只会挤掉真正被
        # "…" 折叠掉的内容（逾期日期、优先级）。备注正文走悬停预览浮层。
        parts.extend(text for text, _key, is_notes in self._meta_items_cache
                     if not is_notes)
        # 资金分配监视：流程摘要 + 环节耗时明细（徽章行放不下的信息在这里看全）
        if self._card.fund:
            parts.append(_fmt_fund_steps_line(self._card))
            days = self._card.fund_step_days()
            spent = [f"{name} {n}{tr('天')}" for name, n in days if n is not None]
            if spent:
                parts.append(tr("环节耗时：") + tr(" → ").join(spent))
            total_days = self._card.fund_total_days()
            if total_days is not None:
                parts.append(tr("流程总用时：{n} 天").format(n=total_days))
        if self._card.labels:
            # 左缘色条是"按标签过滤"的命中区，此前零提示：点卡片最左端
            # 会触发全板过滤，而用户并不知道刚才发生了什么
            parts.append(tr("提示：点击左缘色条可按标签筛选"))
        self.setToolTip("\n".join(parts))

    def eventFilter(self, obj, event):
        """备注徽章：Enter 弹预览浮层；Leave 延迟关闭；左键点击固定/收起"""
        if obj is self._delete_btn:
            # 光标离开 ✕ 本身：父卡的 Leave 可能早已走完（当时光标还在 ✕
            # 上而被留下），这里补一次复核，避免按钮悬在卡上不消失
            if event.type() == QEvent.Leave:
                self._revalidate_hover()
            return False
        if obj is self._workdir_badge:
            if (event.type() == QEvent.MouseButtonPress
                    and event.button() == Qt.LeftButton):
                self.signal_card_workdir_open.emit(self._card.id)
                return True   # 拦截冒泡，避免误开卡片编辑框
            return False
        if obj is self._attach_badge:
            if (event.type() == QEvent.MouseButtonPress
                    and event.button() == Qt.LeftButton):
                self.signal_card_attachment_open.emit(self._card.id)
                return True   # 拦截冒泡，避免误开卡片编辑框
            return False
        if obj is self._notes_badge:
            if event.type() == QEvent.Enter:
                pop = notes_popover()
                if pop.is_pinned():
                    return False   # 已有固定展示：悬停不抢占内容
                badge = self._notes_badge
                global_rect = QRect(badge.mapToGlobal(QPoint(0, 0)),
                                    badge.size())
                # 卡片 tooltip 会压在自绘浮层上叠字：悬停徽章期间暂存清空。
                # 只暂存首次 Enter 的真值——Leave 漏投递（滚动/拖拽路径）
                # 时 tooltip 可能已被上一轮清空，重复暂存会把 "" 存进备份
                if self._tooltip_backup is None:
                    self._tooltip_backup = self.toolTip()
                self.setToolTip("")
                # 徽章控件一并交给浮层：巡检按它的实时矩形判定"光标还在
                # 徽章上"，这是漏投递 Leave（重建/滚动/拖拽）时的收口依据
                pop.show_for(self._card.notes, global_rect, badge)
                return False
            if event.type() == QEvent.Leave:
                if self._tooltip_backup is not None:
                    self.setToolTip(self._tooltip_backup)
                    self._tooltip_backup = None
                notes_popover().schedule_hide()
                return False
            if (event.type() == QEvent.MouseButtonPress
                    and event.button() == Qt.LeftButton):
                self._toggle_notes_pin()
                return True   # 拦截冒泡，避免误开卡片编辑框
            if (event.type() == QEvent.KeyPress
                    and event.key() in (Qt.Key_Return, Qt.Key_Enter,
                                        Qt.Key_Space)):
                self._toggle_notes_pin()   # D-7：键盘与点击同一入口
                return True
        return super().eventFilter(obj, event)

    def _toggle_notes_pin(self) -> None:
        """点击备注徽章：固定展示 ⇄ 收起（另一卡固定中则切换归属）"""
        pop = notes_popover()
        if self._notes_badge is None:
            return
        rect = QRect(self._notes_badge.mapToGlobal(QPoint(0, 0)),
                     self._notes_badge.size())
        if pop.is_pinned() and pop.pinned_for(self._card.id):
            pop.hide_now()                       # 同卡再点一次 → 收起
        else:
            pop.show_pinned(self._card.id, self._card.notes, rect,
                            self._notes_badge)

    def hideEvent(self, event) -> None:
        """卡片隐藏时收起备注浮层并复位悬停态

        只有固定于本卡、或悬停浮层正锚定在本卡徽章上时才收起：浮层全局
        只有一个，锚定关系就是精确归属——其他窗口/旧控件树里的卡片隐藏
        （看板重建销毁等）不该误伤正被悬停的浮层（此前「任何卡隐藏就收」
        在全量套件里被泄漏窗口销毁时的 hide 事件击穿过）。固定于其他卡的
        预览不受牵连。隐藏路径（列折叠、收起为桌宠、隐藏到托盘、最小化）
        只派发 Hide、不派发 Leave，不复位的话删除按钮会在重新展开时
        原样回来。
        """
        if notes_pinned_for(self._card.id):
            notes_popover().hide_now()
        elif notes_popover_anchored_to(self._notes_badge):
            hide_notes_popover()
        self._clear_hover()
        super().hideEvent(event)

    def enterEvent(self, event) -> None:
        self._hovered = True
        if self._delete_btn is not None:
            self._show_delete_btn()
        # 告诉看板"现在悬停的是我"：它会清掉上一张卡的残留悬停态
        # （同列内从 A 划到 B 不触发列级 Enter，靠这里兜住漏投递的 Leave）
        bv = self._board_view()
        if bv is not None:
            bv._on_card_hover(self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        # 光标可能只是移到了 ✕ 上（✕ 是子控件，父卡同样收到 Leave）：
        # 此时留住按钮，等 ✕ 自己的 Leave（eventFilter）复核收尾
        if self._delete_btn is not None and self._delete_btn.underMouse():
            self._hovered = False
        else:
            self._clear_hover()
        super().leaveEvent(event)

    def _show_delete_btn(self) -> None:
        """显示删除按钮（淡入；已有淡入在播或动画开关关闭则直接显示）

        只在"新出现"时起播：enterEvent 在快速划过多张卡时会反复触发，
        每次都重启动画会让按钮一直停在半透明。
        """
        btn = self._delete_btn
        if not btn.isVisible():
            btn.show()
            motion.fade_in(btn, AppConfig.HOVER_ANIM_MS)
        btn.raise_()

    # ── 悬停态收口（删除按钮显隐只经这两个方法）──────────

    def _clear_hover(self) -> None:
        """复位悬停态并收起删除按钮

        悬停态原先只在 leaveEvent 复位，而拖拽（原生模态循环）、隐藏/收起、
        滚动等路径可能压根收不到 Leave；残留的 _hovered 又会被 rebuild()
        当成权威重新 show()，于是一次漏投递就变成"永久不消失"（会话久了
        会累积成多张卡同时残留）。确定已不在本卡上的路径统一走这里，
        失败方向固定为"藏起来"——下次真实悬停自会再显示。
        """
        self._hovered = False
        if self._delete_btn is not None:
            self._delete_btn.hide()
        bv = self._board_view()
        if bv is not None:
            bv._forget_card_hover(self)

    def _revalidate_hover(self) -> None:
        """按光标实际位置复核：既不在本卡也不在 ✕ 上就复位

        用于"可能漏掉 Leave、但不能确定"的复核点（✕ 自身 Leave、主题
        切换、拖拽结束后）。注意 Qt 在原生拖拽循环期间不保证 underMouse()
        已更新，起拖前请用 _clear_hover() 而非这里。
        """
        btn = self._delete_btn
        if self.underMouse() or (btn is not None and btn.underMouse()):
            return
        self._clear_hover()

    # ── 拖拽 ──────────────────────────────────────────────

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._pressing = True
            self._drag_start = event.position().toPoint()
            # 接受按下：这张卡承担本次手势（拖卡片 / 单击编辑）。此前调
            # super() 会 ignore 掉事件，它一路冒泡到主窗口，窗口的"空白处
            # 拖动窗口"逻辑就成了鼠标抓取者——拖卡片同时把窗口也拖走，
            # QDrag 与窗口移动互相打架
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressing and event.buttons() == Qt.LeftButton:
            if ((event.position().toPoint() - self._drag_start)
                    .manhattanLength() > AppConfig.CARD_DRAG_THRESHOLD):
                self._start_drag()
                self._pressing = False
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._pressing:
            self._pressing = False
            # 单击（无明显位移）→ 打开编辑对话框 / 多选
            if ((event.position().toPoint() - self._drag_start)
                    .manhattanLength() <= AppConfig.CARD_DRAG_THRESHOLD):
                if event.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
                    # Ctrl/Cmd+单击：加入/移出多选（优先于色条判定——
                    # 多选手势不被左缘色条热区抢占）
                    self.signal_card_ctrl_clicked.emit(self._card.id)
                elif event.modifiers() & Qt.ShiftModifier:
                    # Shift+单击：锚点到本卡的范围多选
                    self.signal_card_shift_clicked.emit(self._card.id)
                elif (key := self._label_key_at(
                        event.position().toPoint())) is not None:
                    # 点左缘色条 = 按该标签过滤看板（而非打开编辑）
                    self.signal_label_clicked.emit(key)
                else:
                    self.signal_edit_requested.emit(self._card)
        super().mouseReleaseEvent(event)

    def _label_key_at(self, pos: QPoint) -> str | None:
        """点击位置对应的标签色 key（左缘色条区；不在则 None）

        与 paintEvent 的色条几何保持一致：从 x=1 起每条 4px，最多 4 条。
        """
        labels = self._card.labels[:4]
        if not labels:
            return None
        x = pos.x()
        if x < 1 or x >= 1 + 4 * len(labels):
            return None
        return labels[int((x - 1) // 4)]

    def _owning_column(self) -> "ListColumn | None":
        """所在列表列（父链向上找；卡片构造后父链稳定）"""
        from app.views.board_view import ListColumn   # 延迟：模块级会成环
        p = self.parent()
        while p is not None and not isinstance(p, ListColumn):
            p = p.parent()
        return p

    def _show_move_menu(self) -> None:
        """键盘 M：只弹"移动到列表"菜单（右键菜单的子集，免鼠标绕行）"""
        menu = QMenu(self)
        choices: dict = {}
        self._add_move_menu(menu, choices)
        if not choices:
            menu.deleteLater()
            return
        chosen = _popup_menu(menu, self.mapToGlobal(QPoint(0, self.height())))
        menu.deleteLater()
        value = choices.get(chosen)
        if value is not None:
            self.signal_card_move_to.emit(self._card.id, value[1])

    def keyPressEvent(self, event) -> None:
        """键盘操作卡片：Return 编辑 / 空格切换完成 / 方向键移动焦点

        1/2/3/0 直接设优先级、M 换列：这两件事在整理看板时最频繁，此前
        每次都要"打开对话框→改→保存"，键盘用户尤其吃亏。
        Delete/Backspace 删除：删除此前**完全没有键盘路径**——右上角的 ✕
        只在悬停时创建并显示，而隐藏控件连 Tab 都跳过；右键菜单里也只有
        "归档"没有"删除"。删除本身有撤销兜底，不需要二次确认。
        """
        key = event.key()
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.signal_delete_requested.emit(self._card.id)
            event.accept()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.signal_edit_requested.emit(self._card)
            event.accept()
            return
        if key == Qt.Key_Space:
            self.signal_done_toggled.emit(self._card.id, not self._card.done)
            event.accept()
            return
        if key in (Qt.Key_1, Qt.Key_2, Qt.Key_3):
            self.signal_card_priority.emit(self._card.id, key - Qt.Key_0)
            event.accept()
            return
        if key == Qt.Key_0:
            self.signal_card_priority.emit(self._card.id, 0)
            event.accept()
            return
        if key == Qt.Key_M:
            self._show_move_menu()
            event.accept()
            return
        col = self._owning_column()
        if col is not None:
            if key == Qt.Key_Up:
                col.move_card_focus(self, -1)
                event.accept()
                return
            if key == Qt.Key_Down:
                col.move_card_focus(self, 1)
                event.accept()
                return
            if key in (Qt.Key_Left, Qt.Key_Right):
                bv = self._board_view()
                if bv is not None and bv.move_focus_horizontally(
                        col, self, key == Qt.Key_Right):
                    event.accept()
                    return
        super().keyPressEvent(event)

    def _board_view(self):
        p = self.parent()
        from app.views.board_view import BoardView   # 延迟：模块级会成环
        while p is not None and not isinstance(p, BoardView):
            p = p.parent()
        return p

    def _start_drag(self) -> None:
        col = self._owning_column()
        if col is not None and col.is_filtered():
            # 过滤态落点不可靠（列已禁 drop），与其让用户拖一圈被禁止
            # 光标打回，不如起拖前直接说明原因
            self.signal_drag_blocked.emit()
            return
        mime = QMimeData()
        mime.setData(MIME_CARD, self._card.id.encode("utf-8"))
        # 多选成组：拖选中集合里的任一张 = 搬走整组。多选是"我对这几张
        # 一起做事"的宣言，此前拖拽却只搬手上那一张，只能逐张拖或改用
        # 批量栏的"→ 移动"（落点只能到列首）
        group = self._group_drag_ids()
        if group:
            mime.setData(MIME_CARDS,
                         json.dumps(group).encode("utf-8"))
        # 起拖前先复位悬停态：drag.exec() 是原生模态循环，期间与之后都不
        # 保证派发 Enter/Leave；同列重排还会复用同一控件（refresh_cards），
        # 残留的 _hovered 会让 ✕ 赖在卡上不走。顺带让拖拽预览截图不再带着
        # 红色 ✕（此前 grab() 会把正显示的删除按钮一起截进去）
        self._clear_hover()
        drag = QDrag(self)
        drag.setMimeData(mime)
        # 拖拽预览：卡片自身截图（成组时右上角叠一个张数角标）
        pixmap = self.grab()
        if group:
            pixmap = _with_group_badge(pixmap, len(group))
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(pixmap.width() // 2, 14))
        drag.exec(Qt.MoveAction)
        self._pressing = False
        if not shiboken6.isValid(self):
            # exec 的原生模态循环仍处理 Qt 事件：期间提醒/重复任务触发的
            # 刷新可能已销毁本卡（refresh_cards → deleteLater），收尾逻辑
            # 再碰 self 的 C++ 侧会抛 RuntimeError
            return
        # 原生循环结束后保守复核一次（此时 underMouse 可信，光标若仍在
        # 本卡上则保持隐藏也无妨——下一次真实 Enter 会重新显示）
        self._revalidate_hover()

    def _group_drag_ids(self) -> list[str]:
        """本卡属于当前多选、且选中不止一张时返回整组 id（否则空表）

        多选允许跨列，返回顺序按全板列序（不是点击顺序、也不止本列）：
        落点插入后与拖拽前的相对次序一致，且拖影角标 /「归档」「今日」
        按钮拿到的集合与"已选 N 张"计数一致——只收集源列成员会让跨列
        选中时其余卡片原地不动、无任何提示。
        """
        bv = self._board_view()
        col = self._owning_column()
        if bv is None or col is None:
            return []
        selected = bv.selection_ids()
        if len(selected) < 2 or self._card.id not in selected:
            return []
        sel = set(selected)
        ids: list[str] = []
        for list_col in bv._columns:
            for c in list_col.board_list().cards:
                if c.id in sel:
                    ids.append(c.id)
        return ids


def _with_group_badge(pixmap: QPixmap, count: int) -> QPixmap:
    """在拖影右上角叠一个"N"角标（成组拖拽"手上拿着几张"的即时反馈）"""
    out = QPixmap(pixmap)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing)
    d = 22
    x = max(0, out.width() - d - 4)
    rect = QRectF(x, 4, d, d)
    painter.setPen(Qt.NoPen)
    painter.setBrush(to_qcolor(AppTheme.colors()["accent"]))
    painter.drawEllipse(rect)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setBold(True)
    font.setPointSizeF(max(7.0, d * 0.42))
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignCenter, str(count))
    painter.end()
    return out


