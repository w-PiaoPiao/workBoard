# -*- coding: utf-8 -*-
"""控制器职责切片：四导入四导出（自 app_controller.py 纯移动拆出，B-5/4.3）

ImportExportMixin：Trello/Markdown/CSV/备份四路导入与 Markdown/CSV/
单板备份/整仓 zip 四路导出。方法体逐字搬移；self 上的一切属性/方法
（_store、_workspace、_notify…）由 AppController 运行时提供。
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import date
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from app.config import AppConfig
from app.i18n import tr
from app.models import json_io
from app.models.backup import create_workspace_backup
from app.models.board import Board
from app.models.importers import board_from_csv, board_from_markdown, board_from_trello


logger = logging.getLogger(__name__)


class ImportExportMixin:
    """导入 / 导出职责（见模块 docstring）"""

    @classmethod
    def _write_export_csv(cls, path: Path, board) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            # 「重复间隔」列：自定义周期（repeat="custom"）的间隔天数，导入
            # 端按列名匹配、缺列容忍（旧版导出文件没有这列也能读）
            writer.writerow(["列表", "标题", "备注", "标签", "截止日期",
                             "完成", "优先级", "番茄数", "重复", "重复间隔",
                             "创建时间"])
            for lst in board.lists:
                for c in lst.cards:
                    if c.archived:
                        continue
                    writer.writerow([
                        cls._csv_safe(lst.title), cls._csv_safe(c.title),
                        cls._csv_safe(c.notes),
                        # 标签同样可能来自导入/手工数据，公式前缀必须防注入
                        cls._csv_safe(";".join(c.labels)),
                        c.due_date or "",
                        "是" if c.done else "否",
                        AppConfig.PRIORITY_NAMES.get(c.priority, ""),
                        c.pomodoros,
                        AppConfig.REPEAT_NAMES.get(c.repeat, ""),
                        c.repeat_interval if c.repeat == "custom" else "",
                        c.created_at,
                    ])


    @staticmethod
    def _write_export_md(path: Path, board) -> None:
        lines = [f"# 看板导出（{date.today():%Y-%m-%d}）", ""]
        for lst in board.lists:
            cards = [c for c in lst.cards if not c.archived]
            lines.append(f"## {lst.title}")
            lines.append("")
            if not cards:
                lines.append("_（空）_")
                lines.append("")
                continue
            for c in cards:
                mark = "x" if c.done else " "
                extra = ""
                if c.priority:
                    extra += f" {AppConfig.PRIORITY_MARKS.get(c.priority, '')}"
                if c.due_date:
                    extra += f" 📅 {c.due_date}"
                if c.repeat != "never":
                    extra += f" 🔁{AppConfig.REPEAT_NAMES.get(c.repeat, '')}"
                if c.pomodoros:
                    extra += f" 🍅×{c.pomodoros}"
                lines.append(f"- [{mark}] {c.title}{extra}")
                for item in c.checklist:
                    imark = "x" if item.get("done") else " "
                    lines.append(
                        f"      - [{imark}] {item.get('text', '')}")
                for ln in c.notes.splitlines():
                    if ln.lstrip().startswith(("- [", "* [", "+ [")):
                        # 清单样式行转义：否则导出→导入往返一次，手写的
                        # "- [ ] 笔记" 会被还原成上一张卡的 checklist
                        ln = "\\" + ln
                    lines.append(f"      {ln}")
            lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")


    def _on_import_backup(self) -> None:
        """从备份导入：整体数据读入并生成为一块新看板（不影响现有看板）"""
        path, _ = QFileDialog.getOpenFileName(
            self._window, tr("从备份导入"), str(AppConfig.DATA_DIR),
            "JSON (*.json)")
        if not path:
            return
        try:
            doc = json.loads(self._import_text(path))
            if not isinstance(doc, dict):
                raise ValueError(tr("备份文件不是有效的数据结构"))
            new_board = Board.from_dict(doc)
        except (OSError, ValueError, AttributeError, TypeError,
                RecursionError, MemoryError) as e:
            # RecursionError：深嵌套恶意 JSON；MemoryError：超大文件兜底（E-10）
            self._show_error(tr("备份文件无法读取：{err}").format(err=e))
            return
        name = new_board.name or Path(path).stem
        try:
            meta = self._workspace.create_board(name=name, board=new_board)
        except json_io.StoreError as e:
            self._show_error(tr("看板创建失败：{err}").format(err=e))
            return
        # create_board 已把 current_id 指向新板；激活失败（如看板 UI 构建
        # 异常）时索引与 store 脱钩——后续编辑会写进错误归属，必须回滚
        # （_activate_imported_board 同款，B-3）
        if not self._activate_board(
                meta.id,
                notify=tr("已导入为新看板「{name}」").format(
                    name=name or tr("我的看板"))):
            self._workspace.set_current(self._store_board_id)


    def _backup_done(self, path: Path, count: int | None,
                     err: Exception | None) -> None:
        """整仓备份收尾（worker 经 singleShot 回主线程）：恢复光标 + 反馈"""
        QApplication.restoreOverrideCursor()
        if err is not None:
            self._show_error(tr("备份失败：{err}").format(err=err))
            return
        self._notify(tr("已备份 {n} 个文件到 {path}").format(
            n=count, path=str(path)))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


    def _on_export_workspace(self) -> None:
        """整仓备份导出：数据目录打包为 zip（全部看板+模板+附件）

        不含自动备份族（.prev/.snap/.corrupt/.good）与运行态文件；
        恢复 = 解压覆盖数据目录（见 README），单看板走「从备份导入…」。
        打包走单线程池（B-10）：本机离屏实测 20MB 附件 2ms（重复字节
        压缩极快属最优情形），机械盘/真实二进制附件会到秒级——同步
        打包会把 UI 线程冻住且无任何反馈。等待光标起步，完成通知。
        """
        default = Path(str(AppConfig.DATA_DIR)) / \
            f"桌宠看板全部数据备份_{date.today():%Y%m%d}.zip"
        path, _ = QFileDialog.getSaveFileName(
            self._window, tr("导出全部数据"), str(default), "ZIP (*.zip)")
        if not path:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        target = Path(path)
        pool = self._save_pool   # 单线程池：与数据落盘串行，双写者互斥

        def _work() -> None:
            try:
                count = create_workspace_backup(target)
            except (OSError, ValueError) as e:
                self._flush_notifier.run_on_main.emit(
                    self._backup_done, (target, None, e))
                return
            self._flush_notifier.run_on_main.emit(
                self._backup_done, (target, count, None))

        pool.start(_work)


    def _on_export_backup(self) -> None:
        """导出完整看板备份（含归档，可用于日后导入恢复）"""
        board = self._store.load()
        default = Path(str(AppConfig.DATA_DIR)) / \
            f"桌宠看板备份_{date.today():%Y%m%d}.json"
        path, _ = QFileDialog.getSaveFileName(
            self._window, tr("导出备份"), str(default), "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(board.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8")
        except OSError as e:
            self._show_error(tr("导出失败：{err}").format(err=e))
            return
        self._notify(tr("备份已导出到 {path}").format(path=path))


    def _on_export(self, fmt: str) -> None:
        board = self._store.load()
        # 括号必须包住字符串拼接："/" 优先级高于 "+"，先得出 Path 再
        # "+ f'.{fmt}'" 会抛 TypeError（Path 不支持与 str 相加），
        # 任何导出在弹文件框前就崩
        default = Path(str(AppConfig.DATA_DIR)) / \
            (tr("桌宠看板导出_{date}").format(date=f"{date.today():%Y%m%d}")
             + f".{fmt}")
        path, _ = QFileDialog.getSaveFileName(
            self._window, tr("导出看板"), str(default),
            "Markdown (*.md)" if fmt == "md" else "CSV (*.csv)")
        if not path:
            return
        try:
            if fmt == "md":
                self._write_export_md(Path(path), board)
            else:
                self._write_export_csv(Path(path), board)
        except OSError as e:
            self._show_error(tr("导出失败：{err}").format(err=e))
            return
        self._notify(tr("已导出到 {path}").format(path=path))


    def _activate_imported_board(self, board: Board, fallback_name: str,
                                 report: str) -> None:
        if not board.name:
            board.name = fallback_name
        try:
            meta = self._workspace.create_board(name=board.name, board=board)
        except json_io.StoreError as e:
            # 磁盘满/权限问题：写板文件失败不能让导入静默无反馈
            self._show_error(tr("导入失败：{err}").format(err=e))
            return
        if not self._activate_board(
                meta.id,
                notify=tr("已导入看板「{name}」（{report}）").format(
                    name=board.name or tr("我的看板"), report=report)):
            self._workspace.set_current(self._store_board_id)


    def _on_import_csv(self) -> None:
        """导入 CSV 任务清单（本应用导出格式回读）→ 生成新看板"""
        path, _ = QFileDialog.getOpenFileName(
            self._window, tr("导入 CSV"), str(Path.home()), "CSV (*.csv)")
        if not path:
            return
        try:
            # utf-8-sig 兼容带 BOM 的导出文件（与 _write_export_csv 对齐）
            text = self._import_text(path, sig=True)
            board, report = board_from_csv(text, fallback_title=Path(path).stem)
        except (OSError, ValueError, AttributeError, TypeError, csv.Error,
                MemoryError) as e:
            # csv.Error：超长字段（>128KB）/NUL 字节等结构性畸形，ValueError
            # 接不住它（继承自 Exception）——不捕获会让导入直接炸出全局钩子
            self._show_error(tr("导入失败：{err}").format(err=e))
            return
        self._activate_imported_board(board, Path(path).stem, report)


    def _on_import_markdown(self) -> None:
        """导入 Markdown 任务清单 → 生成新看板"""
        path, _ = QFileDialog.getOpenFileName(
            self._window, tr("导入 Markdown"), str(Path.home()),
            "Markdown (*.md *.markdown *.txt)")
        if not path:
            return
        try:
            text = self._import_text(path)
            board, report = board_from_markdown(text,
                                                fallback_title=Path(path).stem)
        except (OSError, ValueError, AttributeError, TypeError,
                MemoryError) as e:
            self._show_error(tr("导入失败：{err}").format(err=e))
            return
        self._activate_imported_board(board, Path(path).stem, report)


    def _on_import_trello(self) -> None:
        """导入外部看板 JSON（Trello 导出格式）→ 生成新看板"""
        path, _ = QFileDialog.getOpenFileName(
            self._window, tr("导入外部看板"), str(Path.home()),
            "JSON (*.json)")
        if not path:
            return
        try:
            doc = json.loads(self._import_text(path))
            board, report = board_from_trello(doc)
        except (OSError, json.JSONDecodeError, ValueError,
                AttributeError, TypeError, RecursionError, MemoryError) as e:
            self._show_error(tr("导入失败：{err}").format(err=e))
            return
        self._activate_imported_board(board, Path(path).stem, report)


    def _import_text(self, path: str, *, sig: bool = False) -> str:
        """读导入文件文本，带大小预检（E-10）；超限抛 ValueError"""
        p = Path(path)
        try:
            size = p.stat().st_size
        except OSError:
            raise   # 交给调用方的 OSError 收口给用户提示
        if size > self.IMPORT_SIZE_LIMIT:
            raise ValueError(tr("文件过大（{mb} MB），导入上限 64 MB").format(
                mb=size // (1024 * 1024)))
        return p.read_text(encoding="utf-8-sig" if sig else "utf-8")
