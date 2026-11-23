# -*- coding: utf-8 -*-
"""泳道打印：把列表里的卡片排成「标题 / 截止时间 / 备注」三列表格并送打印机

设计取舍：
- **布局交给 HTML 表格**（QTextDocument 渲染）而不是 QTableWidget 逐行画：
  Qt 的富文本引擎自带长文本换行与跨页分页，备注写多长都不用自己算行高、
  切页时也不会把卡片行劈成两半。
- **构建与打印分离**：`build_print_html` 是纯函数（不碰 Qt 打印栈，可直接
  断言文案与转义），打印设置对话框收集意图、`build_printer` 配设备、
  `render_to_printer` 才真正输出。
- **不用系统 QPrintDialog**：原生打印面板不吃 Qt 样式表，跟随不了 5 套视觉
  皮肤与深浅色（见 `views.print_setup_dialog`）。打印机 / 份数 / 纸张 /
  方向 / PDF 输出都在应用内对话框里选，确认后直接驱动 QPrinter。
- 归档卡不打印（列里本来就看不到它们），由调用方筛好再传进来；本模块只
  负责"给什么打什么"。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from html import escape

from app.i18n import tr

# 空单元格占位符：留白会被读成"这行没填完"，一个横杠说明"确实没有"
_EMPTY = "—"

# 纸张档位（打印设置对话框与本模块共用；取值即 QPageSize 的常用命名档）
PAPER_NAMES = ("A4", "Letter", "A5")


@dataclass
class PrintOptions:
    """打印设置对话框收集到的意图（HTML 与文档名不在此列）"""

    target: str = "printer"       # "printer" 送打印机 / "pdf" 写 PDF 文件
    printer_name: str = ""        # 空 = 系统默认打印机
    pdf_path: str = ""            # target="pdf" 时的输出文件
    copies: int = 1
    paper: str = "A4"
    landscape: bool = False


@dataclass
class PrintOutcome:
    """打印结果：target="pdf" 时 path 是实际写出的文件路径"""

    target: str
    path: str = ""


# ── 打印机枚举（包一层薄函数：对话框与测试都打桩这里）──────────

def available_printers() -> list[tuple[str, bool]]:
    """[(打印机名, 是否默认), ...]；没有打印系统 / 无打印机时返回空表"""
    try:
        from PySide6.QtPrintSupport import QPrinterInfo
        return [(info.printerName(), info.isDefault())
                for info in QPrinterInfo.availablePrinters()]
    except Exception:      # noqa: BLE001 — 没有打印服务按"无打印机"处理
        return []


def default_printer_name() -> str:
    """系统默认打印机名；没有时返回空串（不抛错）"""
    try:
        from PySide6.QtPrintSupport import QPrinterInfo
        info = QPrinterInfo.defaultPrinter()
        return "" if info.isNull() else info.printerName()
    except Exception:      # noqa: BLE001
        return ""


def _printer_info(name: str):
    """按名字取 QPrinterInfo；空名=默认打印机，取不到返回 None"""
    from PySide6.QtPrintSupport import QPrinterInfo

    if not name:
        info = QPrinterInfo.defaultPrinter()
        return None if info.isNull() else info
    for info in QPrinterInfo.availablePrinters():
        if info.printerName() == name:
            return info
    return None


def _page_size(name: str):
    from PySide6.QtGui import QPageSize

    table = {"A4": QPageSize.A4, "Letter": QPageSize.Letter,
             "A5": QPageSize.A5}
    return QPageSize(table.get(name, QPageSize.A4))


# ── 输出 ──────────────────────────────────────────────────────

def build_printer(options: PrintOptions):
    """按设置构建 QPrinter（只配置，不打印）

    PDF 目标不需要打印机在线；打印机目标在**一台打印机都没有**时立刻报错，
    而不是让 QPrinter 静默打到空设备（用户只会看到"点了没反应"）。
    """
    from PySide6.QtGui import QPageLayout
    from PySide6.QtPrintSupport import QPrinter

    if options.target == "pdf":
        if not options.pdf_path.strip():
            raise ValueError(tr("请先选择 PDF 保存位置"))
        info = None
    else:
        if not available_printers():
            raise RuntimeError(tr("没有可用的打印机"))
        info = _printer_info(options.printer_name)
    printer = QPrinter(info) if info is not None else QPrinter()
    if options.target == "pdf":
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(options.pdf_path)
    printer.setCopyCount(max(1, min(99, int(options.copies or 1))))
    printer.setPageSize(_page_size(options.paper))
    printer.setPageOrientation(
        QPageLayout.Landscape if options.landscape else QPageLayout.Portrait)
    return printer


def render_to_printer(html: str, options: PrintOptions,
                      doc_name: str = "") -> PrintOutcome:
    """把打印 HTML 渲染到 options 指向的目标（打印机 / PDF 文件）"""
    from PySide6.QtGui import QTextDocument

    printer = build_printer(options)
    if doc_name:
        # 打印机队列 / PDF 元数据里的文档名
        printer.setDocName(doc_name)
    doc = QTextDocument()
    doc.setHtml(html)
    doc.print_(printer)
    return PrintOutcome(
        target=options.target,
        path=options.pdf_path if options.target == "pdf" else "")


def print_html(html: str, parent=None, doc_name: str = "",
               card_count: int = 0) -> PrintOutcome | None:
    """弹应用内打印设置对话框（跟随皮肤）并输出；用户取消返回 None"""
    from PySide6.QtWidgets import QDialog

    from app.views.print_setup_dialog import PrintSetupDialog

    dlg = PrintSetupDialog(doc_name, card_count=card_count, parent=parent)
    accepted = dlg.exec() == QDialog.Accepted
    options = dlg.options() if accepted else None
    dlg.deleteLater()
    if options is None:
        return None
    return render_to_printer(html, options, doc_name=doc_name)


# ── 表格构建（纯函数，可脱离 Qt 打印栈断言）────────────────────

def _title_cell(card) -> str:
    title = (getattr(card, "title", "") or "").strip()
    return escape(title) if title else _EMPTY


def _due_cell(card) -> str:
    """截止时间：ISO 日期正常解析后输出；手改数据里的怪值原样打印不吞掉

    数据侧 due_date 只存日期（YYYY-MM-DD），没有时分，所以这里不做任何
    时区/时刻转换——打印件与看板上看到的应当是同一个日期。
    """
    raw = (getattr(card, "due_date", "") or "").strip()
    if not raw:
        return _EMPTY
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return escape(raw)


def _notes_cell(card) -> str:
    """备注：保留换行（HTML 里换行要写成 <br>），空备注留占位符"""
    text = (getattr(card, "notes", "") or "").strip()
    if not text:
        return _EMPTY
    # 先转义再补 <br>：反过来会把用户备注里的 <b> 之类当标签渲染
    return escape(text).replace("\n", "<br>")


def build_print_html(list_title: str, cards, *,
                     printed_on: date | None = None) -> str:
    """生成打印用 HTML：泳道标题 + 「标题 / 截止时间 / 备注」三列表格

    cards 为空时返回只有表头的空表（调用方通常已拦掉空泳道；这里不抛错，
    打印预览里看到空表比弹异常好解释）。标题与备注都是用户数据，一律转义
    ——导入的卡片标题可能含 `<`（E-04 同款口径）。
    """
    day = printed_on or date.today()
    rows = [
        "<tr>"
        f'<td width="40%" valign="top">{_title_cell(card)}</td>'
        f'<td width="20%" valign="top">{_due_cell(card)}</td>'
        f'<td width="40%" valign="top">{_notes_cell(card)}</td>'
        "</tr>"
        for card in cards
    ]
    header = (
        "<tr>"
        f'<th width="40%" align="left" bgcolor="#eeeeee">'
        f"{escape(tr('标题'))}</th>"
        f'<th width="20%" align="left" bgcolor="#eeeeee">'
        f"{escape(tr('截止时间'))}</th>"
        f'<th width="40%" align="left" bgcolor="#eeeeee">'
        f"{escape(tr('备注'))}</th>"
        "</tr>"
    )
    meta = tr("共 {n} 张 · 打印于 {date}").format(
        n=len(rows), date=day.isoformat())
    # 表格用 border/cellpadding 属性而不是 CSS：QTextDocument 的 HTML 子集
    # 支持这些属性，border-collapse 之类的 CSS 则不一定生效。
    # 字号一律走语义标签（h2 / 正文默认），不写字面量 font-size：设计 token
    # 棘轮禁止新增字面量，且 px 字号在打印机 DPI 下不可控——交给文档默认
    # 字体与 HTML 标题层的相对比例，屏幕与纸面读起来才一致。
    return (
        "<html><body>"
        f"<h2>{escape(list_title)}</h2>"
        f'<p style="color:#666666">{escape(meta)}</p>'
        '<table border="1" cellspacing="0" cellpadding="5" width="100%">'
        f"<thead>{header}</thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</body></html>"
    )
