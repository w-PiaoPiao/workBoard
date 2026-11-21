# -*- coding: utf-8 -*-
"""看板侧通用小助手与 MIME 常量（自 board_view.py 纯移动拆出，A-4/4.1）

CardWidget / ListColumn / BoardView / CalendarDialog 四方共用的工具；
独立模块避免卡片与列互相 import 成环。
"""

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu, QWidget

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
