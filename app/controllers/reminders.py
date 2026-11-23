# -*- coding: utf-8 -*-
"""控制器职责切片：日期检查与提醒（自 app_controller.py 纯移动拆出，B-5/4.3）

RemindersMixin：分钟级日期检查（跨天刷新 + 截止提醒 + 自动归档扫描）、
托盘气泡点击跳转、稍后提醒（贪睡）。
"""

from __future__ import annotations

import logging
import time
from datetime import date, timedelta

from PySide6.QtCore import QTimer

from app.config import AppConfig
from app.models import json_io
from app.models.board import Card
from app.i18n import tr


logger = logging.getLogger(__name__)


class RemindersMixin:
    """日期检查 / 截止提醒 / 贪睡职责"""

    def _on_snooze_elapsed(self) -> None:
        """贪睡结束：清掉当天的提醒去重键，让同一批卡片重新提醒一次"""
        self._snooze_until = 0.0
        log = AppConfig.get_remind_log()
        log.pop(date.today().isoformat(), None)
        AppConfig.save_remind_log(log)
        self._check_due_dates()


    def _on_snooze_requested(self) -> None:
        """托盘「稍后提醒」：推迟 N 分钟再提醒（清键重查，见 _on_snooze_elapsed）

        没有待提醒卡片时给出明确回执——菜单项常驻（否则"想推迟时找不到
        入口"），空手点是常态，静默会让人以为点了没用。
        """
        board = self._store.load()
        today = date.today()
        advance = AppConfig.get_remind_advance()

        def _pending(c: Card) -> bool:
            d = c.due_delta(today)
            if d is not None and (d <= 0 or d <= advance):
                return True
            # 资金监视的两道期限同样参与提醒：漏判会让"只有 fund 期限
            # 待提醒"时点「稍后提醒」得到"当前没有待提醒"，而提醒照常弹
            nd = c.fund_next_deadline(today)
            return nd is not None and nd[1] <= advance

        pending = any(_pending(c) for lst in board.lists for c in lst.cards
                      if not c.done and not c.archived)
        if not pending:
            self._notify(tr("当前没有待提醒的截止卡片"))
            return
        minutes = AppConfig.REMIND_SNOOZE_MINUTES
        self._snooze_until = time.monotonic() + minutes * 60
        self._snooze_timer.start()
        self._notify(tr("已推迟提醒 {n} 分钟").format(n=minutes))


    def _on_notification_clicked(self) -> None:
        """气泡被点击：打开它指向的卡片（非截止提醒的通知无跳转目标）"""
        card_id = self._notify_card_id
        self._notify_card_id = None
        if not card_id:
            return
        board = self._store.load()
        lst, card = board.find_card(card_id)
        if card is None or lst is None:
            return
        if not self._window.isVisible():
            self._window.show_and_activate()
            self._open_in_default_view()
        self._window.raise_()
        self._window.activateWindow()
        self._on_card_edit(lst.id, card_id)


    def _check_due_dates(self) -> None:
        """截止提醒：逐卡检查（逾期 / 今天 / 提前 N 天），每天每卡只提醒一次

        提醒签名（card_id:due_date:kind + 日期）持久化到 QSettings，
        同一天重启不再重复轰炸；通知聚合为最多两条主条目 + 数量，
        折叠态时桌宠跳一下示意。提前量在设置里配置（0~3 天）。
        """
        today = date.today()
        advance = AppConfig.get_remind_advance()
        # 贪睡期间不重新提醒：到点由 _on_snooze_elapsed 清掉当天的去重键
        # 再查一次，用户不必因为"刚推迟完又被弹一次"而烦躁
        if time.monotonic() < self._snooze_until:
            return
        board = self._store.load()
        log = AppConfig.get_remind_log()
        log_for_today = set(log.get(today.isoformat(), ()))   # set 判重 O(1)
        items: list[tuple[str, str]] = []   # (卡片标题, 状态文案)
        first_card_id: str | None = None    # 本次提醒的第一张卡（气泡点击目标）
        for lst in board.lists:
            for c in lst.cards:
                if c.done or c.archived:
                    continue
                delta = c.due_delta(today)
                if delta is None:
                    kind = None
                elif delta < 0:
                    kind, label = "overdue", tr("已逾期")
                elif delta == 0:
                    kind, label = "today", tr("今天截止")
                elif 0 < delta <= advance:
                    kind = f"adv{delta}"
                    label = tr("{n} 天后截止").format(n=delta)
                else:
                    kind = None
                if kind is not None:
                    key = f"{c.id}:{c.due_date}:{kind}"
                    if key not in log_for_today:
                        log_for_today.add(key)
                        items.append((c.title, label))
                        if first_card_id is None:
                            first_card_id = c.id
                # 资金分配监视：两道期限（启动 +14/+30 天）并入同套分档，
                # 键带 fund 前缀与普通截止互不干扰
                for n, (dl, limit) in enumerate(c.fund_deadlines(), 1):
                    fdelta = (dl - today).days
                    if fdelta < 0:
                        fkind, flabel = "overdue", tr("已逾期")
                    elif fdelta == 0:
                        fkind, flabel = "today", tr("今天到期")
                    elif 0 < fdelta <= advance:
                        fkind = f"adv{fdelta}"
                        flabel = tr("还剩 {n} 天").format(n=fdelta)
                    else:
                        continue
                    dlabel = tr("2周期限") if limit == 14 else tr("30日期限")
                    key = f"{c.id}:fund{n}:{dl.isoformat()}:{fkind}"
                    if key in log_for_today:
                        continue
                    log_for_today.add(key)
                    items.append((c.title, dlabel + flabel))
                    if first_card_id is None:
                        first_card_id = c.id
        # 清旧日志（只留今天与昨天）：必须无条件执行——放在"无新提醒就
        # 早退"之后会让旧条目在无提醒的日子永不修剪，日志越积越大
        keep = (today.isoformat(),
                (today - timedelta(days=1)).isoformat())
        trimmed = {d: v for d, v in log.items() if d in keep}
        trimmed[today.isoformat()] = sorted(log_for_today)
        if items or trimmed.keys() != log.keys():
            AppConfig.save_remind_log(trimmed)
        if not items:
            return

        parts = [f"「{t}」{k}" for t, k in items[:2]]
        if len(items) > 2:
            parts.append(tr("等 {n} 项").format(n=len(items)))
        # 记下这次提醒指向的卡片：气泡被点击时直接打开它（与文案同一张）
        self._notify_card_id = first_card_id
        self._tray.show_notification(
            tr("截止提醒：{items}").format(items=tr("、").join(parts)))
        if self._window.mode == "collapsed":
            self._pet_view.nudge()


    def _auto_archive_completed(self, notify: bool = True,
                                today: date | None = None) -> int:
        """把完成超过 N 天的卡片移入归档；返回归档张数

        判定用 done_at 的日期部分（勾选完成/拖入完成列时写入）。没有
        done_at 的历史卡片不参与——自动归档一旦启用就大批扫走旧数据，
        风险远大于收益。设置 0（关闭）时直接返回。
        """
        days = AppConfig.get_auto_archive_days()
        if days <= 0:
            return 0
        today = today or date.today()
        cutoff = today - timedelta(days=days)
        board = self._store.load()
        targets: list[Card] = []
        for lst in board.lists:
            for card in lst.cards:
                if card.archived or not card.done:
                    continue
                done_day = self._card_done_day(card)
                if done_day is not None and done_day <= cutoff:
                    targets.append(card)
        if not targets:
            return 0
        self._push_undo()
        for card in targets:
            card.archived = True
        if self._pomo_card_id in {c.id for c in targets}:
            self._pomo_stop()
        self._after_data_change(
            tr("已自动归档 {n} 张已完成卡片").format(n=len(targets))
            if notify else None)
        return len(targets)


    def _auto_archive_if_due(self) -> None:
        """每天最多扫一次待归档卡片（启动与跨天共用同一条路径）

        应用常驻托盘，跨天时不重启也会走到这里（_on_date_check 每分钟一次，
        但当日扫描标记保证真正的全板扫描每天只做一次）。归档后给一条轻提示：
        卡片"凭空消失"比一次可撤销的 toast 更让人不安。
        """
        today = date.today()
        if self._auto_archive_day == today:
            return
        self._auto_archive_day = today
        self._auto_archive_completed(notify=True)


    def _refresh_if_new_day(self) -> None:
        """跨天刷新：日相关的内容全是渲染时快照，进程不重启就永不更新

        看板卡片的截止徽标（今天/明天截止）、桌宠表情与角标（逾期难过）、
        今日清单浮窗、日历的"今天"高亮、归档的周统计都以 date.today() 为
        准，而它们只在数据变更链路上重算。本应用是常驻托盘的小挂件，开着
        过夜是常态：没有这一步，昨天的"明天截止"会一直挂着，直到用户碰出
        一次数据变更或重启进程。看板控件尚未构建（折叠态启动后从未展开）
        时跳过——首次展开本就用最新数据构建，无缺口。
        """
        today = date.today()
        if today == self._ui_day:
            return
        self._ui_day = today
        board = self._store.load()
        stats = board.today_stats(today)
        if self._board_ui_built:
            self._board_view.refresh(board.lists, stats=stats)
        self._refresh_pet_state(stats)
        if (self._today_popover is not None
                and self._today_popover.isVisible()):
            self._today_popover.set_items(
                self._today_focus_items(stats["focus"]),
                done_count=stats["done_today"])
        if (self._calendar_dialog is not None
                and self._calendar_dialog.isVisible()):
            self._refresh_calendar()
        self._refresh_archive()
        # 每日快照：启动快照只覆盖"重启过"的场景，而这个应用是常驻挂件，
        # 一开就是几周——期间数据被逐步改坏时，快照链停在启动那一刻。
        # 跨天时顺手留一份（内容与上一份相同会被 snapshot_board 自身跳过）。
        if any(lst.cards for lst in board.lists):
            try:
                json_io.snapshot_board(self._store.path, has_cards=True)
            except OSError as e:
                logger.warning("每日快照失败: %s", e)


    def _on_date_check(self) -> None:
        """分钟级日期检查：先补跨天刷新，再走截止提醒

        两件事共用同一个定时器（1 分钟一次，空转成本可忽略），职责分开：
        跨天刷新管"视图显示得对不对"，截止提醒管"要不要弹通知"。
        """
        self._refresh_if_new_day()
        self._check_due_dates()
        self._auto_archive_if_due()
