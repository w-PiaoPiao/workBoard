# -*- coding: utf-8 -*-
"""看板侧通用小助手与 MIME 常量（自 board_view.py 纯移动拆出，A-4/4.1）

CardWidget / ListColumn / BoardView / CalendarDialog 四方共用的工具；
独立模块避免卡片与列互相 import 成环。
"""

from PySide6.QtCore import QMimeData, QPoint, QRect, Qt
from PySide6.QtGui import QDrag, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QWidget

from app.config import AppConfig
from app.models.board import BoardList

# 拖拽 MIME 名（看板卡片/列表与日历共用；日历从本模块取）
MIME_LIST = "application/x-petboard-list"
MIME_CARD = "application/x-petboard-card"
# 成组拖拽：单卡走 MIME_CARD（日历等只认单卡的落点也要能接），
# 多选成组时另发这条，落点侧优先取它
MIME_CARDS = "application/x-petboard-cards"

_MAX_WIDGET_H = 16777215    # QWIDGETSIZE_MAX：清除动画期固定高度用


def _decode_mime_id(mime, name: str) -> str:
    """自定义 MIME 载荷的 UTF-8 解码；畸形字节一律空串（A-2）

    MIME 名无认证，任意外部进程可携带畸形字节拖入；异常在原生拖拽
    循环中逸出会打断拖放会话，必须收口成"不认识这个载荷"。
    """
    try:
        return bytes(mime.data(name)).decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        return ""


def _popup_menu(menu: QMenu, global_pos: QPoint):
    """弹出菜单并返回被选中的 QAction（未选中返回 None）

    单独抽一层是为了给测试留接缝：QMenu.exec 是 Shiboken 槽，patch 类属性
    对它无效（PySide6 从 C++ 方法表解析），测试无法在不起真菜单的情况下
    走一遍"选项 → 派发"的完整链路。
    """
    return menu.exec(global_pos)


def _clear_layout_recursive(layout) -> None:
    """递归清空布局：把所有 widget（含子布局内的）立即脱离父级再延迟删除

    只遍历 takeAt 顶层会漏掉子布局里的控件——它们会变成无布局的孤儿
    子件继续叠加渲染（表现为旧徽章/色条铺满卡片）。
    """
    while layout.count():
        item = layout.takeAt(0)
        child_layout = item.layout()
        if child_layout is not None:
            _clear_layout_recursive(child_layout)
            continue
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


def _set_prop(widget: QWidget, name: str, value) -> None:
    """设置动态属性并在值变化时重刷该控件样式

    QSS 属性选择器（[done="true"] 等）只在重新 polish 后生效；这里只
    polish 目标控件本身，不级联整棵子树，因此可以安全地按需调用。
    """
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _begin_list_drag(source: QWidget, board_list: BoardList) -> None:
    """启动整列拖拽：限高缩略拖影 + MIME_LIST 携带列表 id

    列头与列身（空白处）共用同一入口：两处都是"搬走整列"的手势，只是一处
    从标题抓、一处从列内空白抓。

    拖影不再 grab() 整列：几百卡的长列位图可达数 MB 且每次起拖都现截，
    低配机上起拖有顿挫感。改为"列头截图 + 限高灰底"的缩略 ghost——
    拖拽要传达的只是"这一列正在移动"，卡片明细本来就看不见（半透明）。
    """
    mime = QMimeData()
    mime.setData(MIME_LIST, board_list.id.encode("utf-8"))
    drag = QDrag(source)
    drag.setMimeData(mime)
    max_h = AppConfig.LIST_DRAG_GHOST_MAX_H
    pixmap = source.grab()
    if pixmap.height() > max_h:
        # 列头原样保留，其余以圆角灰底补足到 max_h：视觉上是"缩短的列"
        header = getattr(source, "_header", None)
        if header is None and hasattr(source, "_start_rename"):
            header = source   # A-14：列头自身起拖（此前恒 None,ghost 头高 0）
        header_h = header.height() if header is not None else 0
        header_h = min(max(header_h, 0), max_h)
        ghost = QPixmap(pixmap.width(), max_h)
        ghost.fill(Qt.transparent)
        painter = QPainter(ghost)
        painter.setRenderHint(QPainter.Antialiasing)
        if header_h > 0:
            painter.drawPixmap(0, 0,
                               pixmap.copy(0, 0, pixmap.width(), header_h))
        # 主题色自绘按需导入：本模块只在这一处用主题色，延迟导入避免
        # board_common 与 theme/tokens 之间形成模块级依赖
        from app.views.theme import AppTheme, to_qcolor
        body = QRect(0, header_h, pixmap.width(), max_h - header_h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(to_qcolor(AppTheme.colors()["mask_hover"]))
        painter.drawRoundedRect(body.adjusted(4, 2, -4, -4), 8, 8)
        painter.end()
        pixmap = ghost
    drag.setPixmap(pixmap)
    drag.setHotSpot(QPoint(pixmap.width() // 2, min(20, pixmap.height() // 2)))
    drag.exec(Qt.MoveAction)
