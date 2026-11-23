# -*- coding: utf-8 -*-
"""控制器职责切片：惰性对话框生命周期（自 app_controller.py 纯移动拆出，B-5/4.3）

DialogCoordinatorMixin：设置/归档/日历/历史/统计/快捷键六个对话框的
惰性创建、打开、文案刷新桥与数据侧同步刷新。构造期只记账不建窗，
首次打开才实例化；切换语言时按各对话框的刷新能力分别处理。
"""

from __future__ import annotations

import logging
from datetime import date

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog

import app.i18n as i18n
from app.config import AppConfig
from app.models.stats import compute_stats
from app.views.theme import AppTheme
from app.i18n import tr
from app.models import json_io
from app.models.board import Card


logger = logging.getLogger(__name__)


class DialogCoordinatorMixin:
    """对话框生命周期职责"""

    def _on_archive_open(self) -> None:
        from app.views.archive_dialog import ArchiveDialog

        if self._archive_dialog is None:
            self._archive_dialog = ArchiveDialog(self._window)
            self._archive_dialog.signal_restore_requested.connect(
                self._on_card_restore)
            self._archive_dialog.signal_purge_requested.connect(
                self._on_card_purge)
            self._archive_dialog.signal_clear_requested.connect(
                self._on_archive_clear)
        self._archive_dialog.show()
        self._archive_dialog.raise_()
        self._archive_dialog.activateWindow()
        self._refresh_archive()


    def _on_settings_open(self) -> None:
        """打开设置（三处入口共用）：惰性创建并同步当前偏好"""
        from app.views.settings_dialog import SettingsDialog

        if self._settings_dialog is None:
            dlg = SettingsDialog(self._window)
            dlg.signal_theme_selected.connect(self._on_theme_pref_selected)
            dlg.signal_ui_scale_selected.connect(self._on_ui_scale_selected)
            dlg.signal_ui_skin_selected.connect(self._on_ui_skin_selected)
            dlg.signal_language_selected.connect(self._on_language_changed)
            dlg.signal_skin_selected.connect(self._on_settings_skin)
            dlg.signal_animation_toggled.connect(
                self._on_pet_animation_toggled)
            dlg.signal_pet_enabled_toggled.connect(
                self._on_pet_enabled_toggled)
            dlg.signal_always_top_toggled.connect(
                self._on_always_top_toggled)
            dlg.signal_autostart_toggled.connect(self._on_autostart_toggled)
            dlg.signal_remind_advance_changed.connect(
                AppConfig.save_remind_advance)
            dlg.signal_auto_archive_changed.connect(
                self._on_auto_archive_days_changed)
            dlg.signal_default_view_selected.connect(
                AppConfig.save_default_view)
            dlg.signal_global_hotkey_toggled.connect(
                self._on_global_hotkey_toggled)
            dlg.signal_history_open.connect(self._on_history_open)
            i18n.register(dlg.retexts)          # 语言切换整页刷新
            AppTheme.register(dlg.reapply_theme)
            self._settings_dialog = dlg
        self.sync_settings_dialog()
        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()


    def _on_shortcuts_open(self) -> None:
        # 文本输入中的 ? 是普通字符，不弹速查（对话框内的输入也一样）
        fw = QApplication.focusWidget()
        if isinstance(fw, self._TEXT_WIDGET_TYPES):
            return
        if QApplication.activeModalWidget() is not None:
            # 模态对话框开着时焦点可能落在按钮/复选上：再叠一个速查窗
            # 会压住正在编辑的卡片框
            return
        from app.views.shortcuts_dialog import ShortcutsDialog

        dlg = ShortcutsDialog(self._window)
        dlg.setAttribute(Qt.WA_DeleteOnClose)   # 每次按 ? 都建新窗，用完即毁
        dlg.exec()


    def _on_calendar_create(self, iso_date: str) -> None:
        """日历里双击空白格：新建一张截止日为该天的卡片

        先问标题（带速记预览），再把格子日期填进去——标题里写了日期
        （如"明天 交周报"）时以标题为准，用户显式输入优先于双击的落点。
        """
        from app.views.quick_add_dialog import QuickAddDialog

        board = self._store.load()
        if not board.lists:
            self._notify(tr("看板还没有列表，先添加一个列表"))
            return
        dlg = QuickAddDialog(
            tr("新建卡片"),
            tr("{date} 截止的卡片标题").format(date=iso_date),
            tr("例：交周报 !P1 #红"),
            syntax_preview=True,
            parent=self._window)
        accepted = dlg.exec() == QDialog.Accepted
        title = dlg.text().strip()
        dlg.deleteLater()
        if not accepted or not title:
            return
        # 对话框期间可能撤销/切板：重新取当前板
        board = self._store.load()
        if not board.lists:
            self._notify(tr("看板已变更，操作取消"))
            return
        card = self._make_card_from_text(title)
        if not card.due_date:
            card.due_date = iso_date
        target = board.lists[0]
        self._push_undo()
        if target.fund_watch:
            card.ensure_fund()   # 资金监视泳道：新建卡自动补配置
        target.cards.insert(0, card)
        self._pin_cards_visible([card])
        self._after_data_change(
            tr("已添加「{title}」到 {list}").format(
                title=card.title, list=target.title))


    def _on_calendar_edit(self, card_id: str) -> None:
        board = self._store.load()
        lst, card = board.find_card(card_id)
        if card is None:
            return
        self._on_card_edit(lst.id, card_id)


    def _on_calendar_due_change(self, card_id: str, iso_date: str) -> None:
        """日历拖放改期"""
        if not iso_date:
            return
        board = self._store.load()
        _lst, card = board.find_card(card_id)
        if card is None:
            return
        if card.due_date == iso_date:
            # 拖回同一天：不留空撤销步；但必须有反馈（D-1）——拖拽本身
            # 已有落点高亮，静默早退让用户无法判断改期是否生效
            self._notify(tr("截止日期本来就是 {date}").format(date=iso_date))
            return
        self._push_undo()
        card.due_date = iso_date
        self._after_data_change(
            tr("已改为 {date} 截止").format(date=iso_date))


    def _refresh_stats(self) -> None:
        """统计对话框开着时重算聚合（数据变更/切板/恢复后同步）"""
        dlg = self._stats_dialog
        if dlg is None:
            return
        board = self._store.load()
        if any(lst.cards for lst in board.lists):
            dlg.set_summary(compute_stats(board, date.today()))
        else:
            dlg.set_summary(None)


    def _on_stats_open(self) -> None:
        """打开统计对话框：完成趋势 / 标签·列表分布 / 番茄统计"""
        from app.views.stats_dialog import StatsDialog

        if self._stats_dialog is None:
            dlg = StatsDialog(self._window)
            self._stats_dialog = dlg
        self._refresh_stats()
        self._stats_dialog.show()
        self._stats_dialog.raise_()
        self._stats_dialog.activateWindow()


    def _refresh_history(self) -> None:
        """历史对话框开着时重注当前看板的快照清单（切板/恢复后同步）"""
        dlg = self._history_dialog
        if dlg is None:
            return
        dlg.set_items(json_io.list_snapshots(self._store.path))


    def _on_history_open(self) -> None:
        """打开历史版本对话框：浏览本看板的启动快照并恢复"""
        from app.views.history_dialog import HistoryDialog

        if self._history_dialog is None:
            dlg = HistoryDialog(self._window)
            dlg.signal_restore_requested.connect(self._on_restore_snapshot)
            self._history_dialog = dlg
        self._refresh_history()
        self._history_dialog.show()
        self._history_dialog.raise_()
        self._history_dialog.activateWindow()


    def _refresh_calendar(self, year: int | None = None,
                          month: int | None = None) -> None:
        """按 (年, 月) 汇总当前看板的截止日期分布并注入日历"""
        dlg = self._calendar_dialog
        if dlg is None:
            return
        y = year if year is not None else dlg.current_year()
        m = month if month is not None else dlg.current_month()
        board = self._store.load()
        due_map: dict[str, list[Card]] = {}
        for lst in board.lists:
            for c in lst.cards:
                if c.archived or not c.due_date:
                    continue
                try:
                    d = date.fromisoformat(c.due_date)
                except ValueError:
                    continue
                if d.year == y and d.month == m:
                    due_map.setdefault(c.due_date, []).append(c)
        dlg.set_month(y, m, due_map)


    def _on_calendar_open(self) -> None:
        from app.views.calendar_view import CalendarDialog

        if self._calendar_dialog is None:
            dlg = CalendarDialog(self._window)
            dlg.signal_month_changed.connect(
                lambda y, m: self._refresh_calendar(y, m))
            dlg.signal_due_change.connect(self._on_calendar_due_change)
            dlg.signal_edit_requested.connect(self._on_calendar_edit)
            dlg.signal_create_requested.connect(self._on_calendar_create)
            self._calendar_dialog = dlg
        self._refresh_calendar()
        self._calendar_dialog.show()
        self._calendar_dialog.raise_()
        self._calendar_dialog.activateWindow()
