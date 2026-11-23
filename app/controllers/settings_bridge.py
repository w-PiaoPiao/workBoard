# -*- coding: utf-8 -*-
"""控制器职责切片：设置偏好同步（自 app_controller.py 纯移动拆出，B-5/4.3）

SettingsBridgeMixin：设置页/菜单发出的偏好变更——密度、视觉皮肤、
自启动、主题三态、语言、桌宠开关/动画/皮肤、窗口置顶——落盘并广播
到全部视图。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

import app.i18n as i18n
from app.config import AppConfig
from app.services import autostart
from app.i18n import set_lang
from app.i18n import tr
from app.views import motion
from app.views.theme import AppTheme


logger = logging.getLogger(__name__)


class SettingsBridgeMixin:
    """设置偏好同步职责"""

    def _on_always_top_toggled(self, on: bool) -> None:
        self._window.set_always_on_top(on)
        AppConfig.save_always_on_top(on)
        # 三处入口（桌宠右键 / 托盘菜单 / 菜单栏）勾选态保持一致
        self._pet_view.set_always_top_checked(on)
        self._tray.set_always_top_checked(on)
        act = getattr(self, "_menu_act_always_top", None)
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)


    def _on_pet_skin_selected(self, key: str) -> None:
        AppConfig.save_pet_skin(key)
        # 三个入口（桌宠右键菜单 / 设置页 / 落盘偏好）保持同一份真相：
        # 在设置页换肤后菜单里的旧皮肤不该继续显示勾选，反之亦然
        self._pet_view.set_skin_checked(key)
        if self._settings_dialog is not None:
            self._settings_dialog.set_skin(key)


    def _on_pet_enabled_toggled(self, on: bool) -> None:
        """桌宠显示总开关：落盘 → 窗口形态迁移 → 菜单文案对齐 → 提示

        关闭时若正处桌宠态，set_pet_enabled 内部会就地展开为看板（设置
        对话框是主窗口的模态子窗，主窗口不能藏走）；通知按窗口形态自动
        走 toast / 托盘气泡。
        """
        AppConfig.save_pet_enabled(on)
        self._window.set_pet_enabled(on)
        act = getattr(self, "_menu_act_collapse", None)
        if act is not None:
            act.setText(self._collapse_menu_text())
        self._notify(tr("桌宠已开启") if on
                     else tr("桌宠已关闭：收起看板将直接隐藏到托盘"))


    def _on_pet_animation_toggled(self, enabled: bool) -> None:
        """"暂停动画"总开关：同时管住桌宠待机与全部过渡动效

        Qt 6.10 的 QStyleHints 没有任何 motion/reduce 成员（已核实），
        无法自动跟随系统辅助功能设置，应用内开关是唯一调节手段，
        因此必须覆盖全部动画而不只是桌宠那几段。
        """
        AppConfig.save_animation_enabled(enabled)
        motion.set_enabled(enabled)
        self._pet_view.set_animation_enabled(enabled)
        if enabled:
            self._window.start_collapsed_idle()


    def _on_theme_selected(self, mode: str) -> None:
        AppTheme.set_mode(mode)
        AppConfig.save_theme_mode(AppTheme.mode())


    def _on_language_changed(self, lang: str) -> None:
        """切换语言：广播（设置页即时刷新）+ 全应用静态/动态文案刷新"""
        i18n.set_lang(lang)               # 已注册回调先跑（设置页自身）
        AppConfig.save_language(lang)
        self._board_view.reapply_texts()  # 静态文案 + 清卡片指纹
        self._refresh_views_only()        # 全板 rebuild 徽章/tooltip + 浮窗
                                          #（B-9：不再标脏落盘）
        self._pet_view.reapply_texts()
        self._tray.reapply_texts()
        if AppConfig.IS_MACOS:
            self._reapply_menu_texts()
        self._window.reapply_texts()
        from app.views.notes_popover import retexts_if_created
        retexts_if_created()
        if self._archive_dialog is not None:
            self._archive_dialog.retexts()
        # 日历对话框文案是构造期快照：直接重建（下次打开取新语言）
        if self._calendar_dialog is not None:
            self._calendar_dialog.close()
            self._calendar_dialog.deleteLater()
            self._calendar_dialog = None
        # 统计对话框同理（分区标题/空态是构造期快照）
        if self._stats_dialog is not None:
            self._stats_dialog.close()
            self._stats_dialog.deleteLater()
            self._stats_dialog = None
        # 历史版本对话框有现成 retexts()（快照行按 _last_items 整组重建）
        if self._history_dialog is not None:
            self._history_dialog.retexts()


    def _on_theme_pref_selected(self, mode: str) -> None:
        """设置里的三态主题：原始模式（含 system）落盘，供跟随系统切换"""
        AppConfig.save_theme_mode(mode)
        AppTheme.set_mode(mode)
        act = getattr(self, "_menu_act_dark", None)
        if act is not None and act.isChecked() != (AppTheme.mode() == "dark"):
            act.blockSignals(True)
            act.setChecked(AppTheme.mode() == "dark")
            act.blockSignals(False)


    def _on_autostart_toggled(self, on: bool) -> None:
        """开机自启动开关：写系统启动项，失败则连偏好带开关一起回滚

        写注册表/LaunchAgents 可能被权限或企业策略拒绝，此时若只留下"已开启"
        的界面状态，用户要到下次开机才发现根本没起来。
        """
        svc = autostart.get_autostart()
        ok = svc is not None and (svc.enable() if on else svc.disable())
        if not ok:
            AppConfig.save_autostart(not on)
            if self._settings_dialog is not None:
                self._settings_dialog.set_autostart(not on)
            self._notify(tr("开机自启动设置失败（系统权限或策略限制）"))
            return
        AppConfig.save_autostart(on)
        self._notify(tr("已开启开机自启动") if on else tr("已关闭开机自启动"))


    def _on_ui_skin_selected(self, skin: str) -> None:
        """视觉皮肤切换：落盘 + 重下样式表 + 各视图按皮肤重建

        与密度同一套"先落盘、再让界面跟上"的顺序：下次启动直接是新皮肤，
        即使本轮重下样式表被打断也不会丢掉用户的选择。

        与 `_on_ui_scale_selected` 的区别：换皮肤不缩放字号/间距，**布局
        不变**，所以不需要等待光标；但它要重建的东西比换深浅色多
        （徽章文本、列头字体、板底骨架、卡片自绘），见各视图的
        reapply_skin()。
        """
        if skin not in AppConfig.UI_SKINS:
            return
        AppConfig.save_ui_skin(skin)
        if AppTheme.skin() == skin:
            # 已经是这套皮肤（打开设置时回写同一值）：不必再付一次全树
            # 重 polish 的代价
            return
        app = QApplication.instance()
        if app is None:
            AppTheme.set_skin(skin)
            return

        def _reapply() -> None:
            try:
                AppTheme.set_skin(skin)     # 内部会 apply() 并广播皮肤回调
            finally:
                self._refresh_for_skin()

        QTimer.singleShot(0, _reapply)


    def _on_ui_scale_selected(self, scale: str) -> None:
        """界面密度切换：落盘 + 重下样式表

        QSS 里的字号/间距/圆角都是生成时焊死的数值，改档位等于重拼整份
        样式表——没有别的通道，所以必须走 AppTheme.apply()。

        **代价是实测出来的**：300 张卡（2242 个控件）下，`apply()` 里
        `QApplication.setStyleSheet()` 一次要 665ms（board 自己那份 155ms；
        基准字体 0.1ms、调色板 0ms，都不是瓶颈）。这是 Qt 重 polish 整棵树
        的固有成本，没有更便宜的通道。

        所以这里不假装它瞬时：先落盘（下次启动立刻是新档位），再把重下推到
        下一轮事件循环，中间挂等待光标——用户看到的是"在切换"而不是一次
        莫名其妙的卡顿。设置页的分段控件已经先把选中态画出来了，视觉上
        不会觉得点击没生效。
        """
        AppConfig.save_ui_scale(scale)
        app = QApplication.instance()
        if app is None:
            AppTheme.apply()
            return
        app.setOverrideCursor(Qt.WaitCursor)

        def _reapply() -> None:
            try:
                AppTheme.apply()
            finally:
                app.restoreOverrideCursor()

        QTimer.singleShot(0, _reapply)
