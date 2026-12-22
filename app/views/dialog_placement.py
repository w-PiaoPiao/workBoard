# -*- coding: utf-8 -*-
"""多屏弹窗定位：显式把顶层对话框放到锚点窗口此刻所在的屏幕。

背景：QDialog 的默认居中（QDialog::showEvent → adjustPosition）取的是
parent->window()->screen()，即 QWindow 缓存的屏幕归属。若该缓存落后于窗口
真实位置（典型：开机自启时尚未识别到副屏，之后接入并把主窗拖到副屏），
弹窗会被夹回旧屏。本模块不信任那份缓存：先按锚点窗口此刻的
frameGeometry 找屏（QGuiApplication.screenAt），找不到再按相交面积、
窗口句柄、鼠标所在屏、主屏依次兜底，并在目标屏的 availableGeometry 内
居中 + 夹取。

`DialogPlacementFilter` 挂在 QApplication 上，在 QDialog 的 Show 事件到达
QDialog::showEvent 之前完成显式 move()（会置 WA_Moved，Qt 随后便跳过
adjustPosition），因此覆盖应用内所有 Qt 顶层 QDialog——包括 QMessageBox
与 Qt 自绘的文件选择框；缓存复用的非模态弹窗每次 show() 都会重新归位。

边界：Windows/macOS 上默认走系统原生面板的 QFileDialog（由平台 helper
控制窗口）不经过这里的 Qt 顶层窗口定位；QMenu、TodayPopover、NotesPopover、
tooltip 等非 QDialog 浮层也不在范围。已打开的非模态窗不随主窗移动实时
迁移，只在下次显示时重新归位。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QRect, QSize
from PySide6.QtGui import QCursor, QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication, QDialog, QWidget

logger = logging.getLogger(__name__)

# 弹窗与目标屏可用区边缘的最小间距（逻辑像素）
DIALOG_SCREEN_MARGIN = 8


def _screens() -> list[QScreen]:
    """当前所有屏幕（独立函数便于测试替换为假屏）。"""
    return list(QGuiApplication.screens())


def _screen_at(pos) -> QScreen | None:
    return QGuiApplication.screenAt(pos)


def _cursor_pos():
    return QCursor.pos()


def _primary_screen() -> QScreen | None:
    return QGuiApplication.primaryScreen()


def _anchor_window(anchor: QWidget | None) -> QWidget | None:
    """锚点若是子控件，取其顶层窗口；顶层窗口返回自身。"""
    if anchor is None:
        return None
    return anchor.window()


def resolve_target_screen(anchor: QWidget | None) -> QScreen | None:
    """按锚点窗口“此刻”的实际几何解析目标屏。

    顺序：frameGeometry 中心所在屏 → 与窗口相交面积最大的屏 →
    （锚点可见时）QWindow 记录的屏 → 鼠标所在屏 → 主屏。
    """
    screens = _screens()
    if not screens:
        return None
    top = _anchor_window(anchor)
    if top is not None:
        frame = top.frameGeometry()
        if frame.isValid() and not frame.isEmpty():
            screen = _screen_at(frame.center())
            if screen is not None:
                return screen
            best: QScreen | None = None
            best_area = 0
            for s in screens:
                inter = s.geometry().intersected(frame)
                area = (max(0, inter.width()) * max(0, inter.height()))
                if area > best_area:
                    best, best_area = s, area
            if best is not None:
                return best
            if top.isVisible():
                handle = top.windowHandle()
                if handle is not None and handle.screen() is not None:
                    return handle.screen()
    # 无锚点 / 锚点完全不在任何现有屏内：鼠标所在屏优先，再退回主屏
    cursor_screen = _screen_at(_cursor_pos())
    if cursor_screen is not None:
        return cursor_screen
    return _primary_screen()


def target_available_geometry(anchor: QWidget | None) -> QRect:
    """锚点窗口所在屏的可用区（逻辑坐标）；没有屏幕时返回空 QRect。"""
    screen = resolve_target_screen(anchor)
    if screen is None:
        return QRect()
    return screen.availableGeometry()


def compute_dialog_rect(anchor_frame: QRect, dialog_frame_size: QSize,
                        available: QRect,
                        margin: int = DIALOG_SCREEN_MARGIN) -> QRect:
    """纯函数：在 available 内，把 dialog_frame_size 的弹窗框居中到锚点框并夹取。

    - anchor_frame 无效/为空时在 available 内居中。
    - 弹窗比可用区还大时贴可用区左上角（留 margin），保证标题栏可见；
      不在这里强行缩小（各对话框的最小尺寸约束由对话框自己决定）。
    """
    w = max(0, dialog_frame_size.width())
    h = max(0, dialog_frame_size.height())
    if available.isEmpty():
        return QRect(anchor_frame.topLeft(), QSize(w, h)) if anchor_frame.isValid() \
            else QRect(0, 0, w, h)

    if anchor_frame.isValid() and not anchor_frame.isEmpty():
        cx = anchor_frame.center().x()
        cy = anchor_frame.center().y()
    else:
        cx = available.x() + available.width() // 2
        cy = available.y() + available.height() // 2

    # 先相对锚点中心居中，再夹进可用区（含 margin）
    left = cx - w // 2
    top = cy - h // 2
    min_x = available.x() + margin
    max_x = available.x() + available.width() - w - margin
    min_y = available.y() + margin
    max_y = available.y() + available.height() - h - margin
    x = min_x if max_x < min_x else max(min_x, min(left, max_x))
    y = min_y if max_y < min_y else max(min_y, min(top, max_y))
    return QRect(x, y, w, h)


def fit_rect_to_screens(rect: QRect, available_rects: list[QRect]) -> QRect:
    """纯函数：把窗口矩形夹进最合适的屏幕可用区（用于恢复上次窗口位置）。

    优先选与 rect 相交面积最大的可用区；完全不相交时选离 rect 中心最近的
    可用区。随后把矩形左上角夹进该可用区，尺寸不变（窗口过大时贴左上角）。
    """
    if not available_rects or not rect.isValid() or rect.isEmpty():
        return QRect(rect)
    best = max(
        available_rects,
        key=lambda a: max(0, a.intersected(rect).width()) *
        max(0, a.intersected(rect).height()),
    )
    inter_area = max(0, best.intersected(rect).width()) * \
        max(0, best.intersected(rect).height())
    if inter_area == 0:
        cx, cy = rect.center().x(), rect.center().y()

        def _dist2(a: QRect) -> int:
            dx = max(a.x() - cx, 0, cx - (a.x() + a.width() - 1))
            dy = max(a.y() - cy, 0, cy - (a.y() + a.height() - 1))
            return dx * dx + dy * dy

        best = min(available_rects, key=_dist2)
    max_x = best.x() + best.width() - rect.width()
    max_y = best.y() + best.height() - rect.height()
    x = best.x() if max_x < best.x() else max(best.x(), min(rect.x(), max_x))
    y = best.y() if max_y < best.y() else max(best.y(), min(rect.y(), max_y))
    return QRect(x, y, rect.width(), rect.height())


def _ensure_window_handle(dialog: QWidget):
    """确保顶层控件已有原生窗口（frameGeometry 才能带上标题栏等窗框）。"""
    handle = dialog.windowHandle()
    if handle is None:
        dialog.winId()
        handle = dialog.windowHandle()
    return handle


def fit_client_size_to_available(client_size: QSize, frame_extra_w: int,
                                 frame_extra_h: int, available: QRect,
                                 margin: int = DIALOG_SCREEN_MARGIN) -> QSize:
    """纯函数：弹窗框（客户区 + 标题栏/边框开销）放不进可用区时，算出应缩到的客户区尺寸。

    放得下（框 + 两侧 margin ≤ 可用区）则原样返回 client_size。返回的只是
    目标值；QWidget.resize() 仍会被控件自身 min/max 约束，最小尺寸仍放不下
    时由 compute_dialog_rect 贴左上角兜底。
    """
    max_frame_w = available.width() - margin * 2
    max_frame_h = available.height() - margin * 2
    if max_frame_w <= 0:
        max_frame_w = max(1, available.width())
    if max_frame_h <= 0:
        max_frame_h = max(1, available.height())
    fit_w = max(1, max_frame_w - max(0, frame_extra_w))
    fit_h = max(1, max_frame_h - max(0, frame_extra_h))
    return QSize(min(client_size.width(), fit_w),
                 min(client_size.height(), fit_h))


def place_dialog(dialog: QWidget, anchor: QWidget | None = None,
                 margin: int = DIALOG_SCREEN_MARGIN) -> QRect:
    """把顶层 dialog 显式放到 anchor（默认取其父窗）所在屏并居中。

    返回计算出的弹窗框（frame 坐标）。应在 dialog 显示前调用；配合
    DialogPlacementFilter 时由过滤器在 Show 事件里调用。
    """
    top_anchor = _anchor_window(anchor)
    if top_anchor is None:
        top_anchor = _anchor_window(dialog.parentWidget())
    screen = resolve_target_screen(top_anchor)
    if screen is None:
        return dialog.frameGeometry()
    available = screen.availableGeometry()
    if available.isEmpty():
        return dialog.frameGeometry()

    handle = _ensure_window_handle(dialog)
    # 同步 QWindow 的屏归属：弹窗后续再被居中/夹取时也按目标屏算 DPI
    # （测试会用非 QScreen 的假屏替身验证纯坐标逻辑，此时跳过平台调用）
    if (handle is not None and isinstance(screen, QScreen)
            and handle.screen() is not screen):
        handle.setScreen(screen)

    # 已在 Show 事件中：frameGeometry 已含原生窗框（标题栏）；直接调用
    # （显示前）时 _ensure_window_handle 后同样可用。若平台未提供窗框信息，
    # 退回客户区尺寸，至少保证位置居中且不出可用区。
    client_size = dialog.size()
    frame_size = dialog.frameGeometry().size()
    if frame_size.width() < client_size.width() or frame_size.height() < client_size.height():
        frame_size = QSize(client_size)
    extra_w = max(0, frame_size.width() - client_size.width())
    extra_h = max(0, frame_size.height() - client_size.height())
    # 关键：按“窗框”而非仅客户区夹尺寸。Windows 标题栏约 31px，若只把
    # 客户区夹进可用区，frame 底部会压到任务栏/屏幕外（卡片弹窗底部按钮
    # 行正好在客户区最下方）。放不下时先缩小客户区（内部滚动区/布局自适应），
    # 不越过控件自身最小尺寸；最小尺寸仍放不下则交给 compute_dialog_rect 兜底。
    fit_client = fit_client_size_to_available(
        client_size, extra_w, extra_h, available, margin)
    if fit_client != client_size:
        dialog.resize(fit_client)
        client_size = dialog.size()
        frame_size = QSize(client_size.width() + extra_w,
                           client_size.height() + extra_h)

    anchor_frame = (top_anchor.frameGeometry()
                    if top_anchor is not None else QRect())
    target = compute_dialog_rect(anchor_frame, frame_size, available, margin)
    dialog.move(target.topLeft())
    return target


class DialogPlacementFilter(QObject):
    """应用级事件过滤器：每个顶层 QDialog 显示前显式归位到锚点窗口所在屏。

    只在 QEvent.Show 上做事（其余事件一次类型判断即返回）。基准（本机
    QCoreApplication.sendEvent 20 万次）相较未安装过滤器，单事件 Python
    回调开销 <1µs；换来的是所有现有及未来 QDialog 的集中兜底。
    """

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt 命名
        if event.type() == QEvent.Type.Show and isinstance(watched, QDialog):
            dialog = watched
            # 与 QDialog::showEvent 同口径：spontaneous（如最小化后由系统恢复）
            # 不是一次新的“打开”，不抢窗口管理器的位置。
            if dialog.isWindow() and not event.spontaneous():
                try:
                    place_dialog(dialog)
                except Exception:  # noqa: BLE001 — 定位失败不得拦住弹窗显示
                    logger.exception("弹窗定位失败，回退 Qt 默认位置")
        return False


def install_dialog_placement(
        app: QApplication | None = None) -> DialogPlacementFilter | None:
    """安装应用级弹窗定位过滤器（幂等；随 app 存活）。"""
    if app is None:
        app = QApplication.instance()
    if app is None:
        return None
    existing = getattr(app, "_dialog_placement_filter", None)
    if isinstance(existing, DialogPlacementFilter):
        return existing
    flt = DialogPlacementFilter(app)
    app.installEventFilter(flt)
    app._dialog_placement_filter = flt
    return flt
