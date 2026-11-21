# -*- coding: utf-8 -*-
"""i18n 测试：tr 中英切换、广播回调、显示名函数、系统语言探测

语言是模块级全局态：每个用例结束后必须恢复 zh，避免污染其他测试。
"""

import ast
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PET_BOARD_DATA_DIR"] = tempfile.mkdtemp()

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from PySide6.QtWidgets import QApplication

_qapp = QApplication.instance() or QApplication([])

from app import i18n
from app.config import AppConfig


def _tearDownModule():
    i18n.set_lang("zh")


# ── tr() 文案覆盖扫描 ─────────────────────────────────────────
# tr() 的 key 就是中文原文；命中失败时**静默回退中文**，英文界面下表现为
# "这一条没翻"，没有任何运行时错误可供断言。审计正是靠人工比对才发现两条
# 对不上：一条文案漂移（调用点改了措辞、词典键没跟上）、一条全角 ＋/半角 +
# 不一致。这里把"逐字命中"变成机械检查。

_APP_DIR = _ROOT / "app"
_I18N_PATH = _ROOT / "app" / "i18n.py"
_CJK = re.compile(r"[\u4e00-\u9fff]")

# 死词条豁免清单（F-05 棘轮基线，2026-11-22 登记，只减不增）：
# - format 拼接片段 / 动态查表键值（' → '、'每周'、'财政' 等经显示函数或
#   字符串拼合使用，静态扫描天然扫不到）
# - 历史遗留的过时文案（'看板还是空的\\n点击右上角…' 两个旧变体）
# 新增词条若无 tr() 调用点，test_no_dead_entries 会红——先清词条再入库
_DEAD_ENTRY_WHITELIST = [
    " → ",
    "CSV（.csv）",
    "Markdown（.md）",
    "{n} B",
    "{n} KB",
    "{n} MB",
    "{title} ×{n}",
    "⌘+单击 / Shift+单击",
    "、",
    "上会",
    "专注完成！休息一下",
    "专注完成！累计 {n} 个番茄",
    "今日已完成 3 张，节奏不错！",
    "今日已完成 5 张，收工级表现！",
    "会签下达文件",
    "全部完成！桌宠为你鼓掌",
    "出会议纪要",
    "分管",
    "分管批复",
    "剪切",
    "只显示未完成的：星标 / 已逾期 / 今天截止",
    "司法局回复",
    "商市财政局代上会",
    "复制",
    "导入 Markdown…",
    "导入外部看板…",
    "导入将替换当前看板（建议先导出备份）。\n继续？",
    "导出 CSV",
    "导出 Markdown",
    "已切换看板",
    "已导入备份",
    "常务会",
    "应用启动失败：{err}",
    "应用已在运行，请查看系统托盘。",
    "征求司法局意见",
    "律师法律意见",
    "快捷键…",
    "打开归档",
    "报分管",
    "报政府常务会",
    "排序",
    "收集分配方案",
    "数据目录不可写：{path}\n\n请把应用放到可写目录，或用环境变量 PET_BOARD_DATA_DIR 指定一个可写目录。",
    "数据目录不可用：{path}\n{err}",
    "文件",
    "新建列表",
    "本次以默认看板启动。",
    "查看已归档卡片并恢复",
    "每周",
    "每天",
    "汇总上会材料",
    "法规处法律意见",
    "深色主题",
    "看板还是空的\n点击右上角「+ 添加列表」创建第一列",
    "看板还是空的\n点击右上角「»」→「+ 添加列表」创建第一列",
    "粘贴",
    "补充说明、链接、清单…\n（记进度时点右上角「插入当前时间」）",
    "视图",
    "详情见日志文件：{path}",
    "财政",
    "财政二次去函",
    "财政去函",
    "财政复函",
    "资金入库追加",
    "资金文件下达",
    "退出应用",
    "送律师",
    "；",
]



def _tr_literals(path: Path):
    """产出 (行号, 文案)：文件里所有 `tr("中文…")` 的字面量

    - 只认字符串常量：`tr(f"…{x}")` 这类动态插值不是 key，跳过；
    - 隐式拼接的多行字面量由 AST 合并成一个常量后比对——文案漂移最容易
      发生在这种跨行长句上（词典键也必须写成同样的拼接）；
    - `i18n.tr(...)` 的限定调用一并覆盖。
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_tr = ((isinstance(func, ast.Name) and func.id == "tr")
                 or (isinstance(func, ast.Attribute) and func.attr == "tr"))
        if not is_tr:
            continue
        for arg in node.args:
            if (isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and _CJK.search(arg.value)):
                yield node.lineno, arg.value


class TrTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("zh")

    def test_zh_returns_source(self):
        i18n.set_lang("zh")
        self.assertEqual(i18n.tr("删除卡片"), "删除卡片")

    def test_en_translates_and_falls_back(self):
        i18n.set_lang("en")
        self.assertEqual(i18n.tr("删除卡片"), "Delete card")
        # 未收录词条回退中文原文，不抛错
        self.assertEqual(i18n.tr("不存在的词条xyz"), "不存在的词条xyz")

    def test_set_lang_broadcasts_once_on_change(self):
        calls = []
        i18n.set_lang("zh")            # 归零
        cb = lambda: calls.append(i18n.lang())
        i18n.register(cb)
        try:
            i18n.set_lang("en")
            i18n.set_lang("en")        # 同值切换短路
            self.assertEqual(calls, ["en"])
        finally:
            i18n.set_lang("zh")
            i18n.unregister(cb)

    def test_unregister_stops_broadcast(self):
        """显式退订后不再收到语言切换回调"""
        calls = []
        i18n.set_lang("zh")
        cb = lambda: calls.append(i18n.lang())
        i18n.register(cb)
        i18n.unregister(cb)
        try:
            i18n.set_lang("en")
            self.assertEqual(calls, [])
        finally:
            i18n.set_lang("zh")

    def test_format_style_entries(self):
        i18n.set_lang("en")
        self.assertEqual(i18n.tr("匹配 {n} 张").format(n=3), "3 matched")
        self.assertEqual(i18n.tr("今日 {n}").format(n=0), "Today 0")

    def test_display_functions_follow_lang(self):
        self.assertEqual(i18n.label_display("red"), "红色")
        i18n.set_lang("en")
        self.assertEqual(i18n.label_display("red"), "Red")
        self.assertEqual(i18n.repeat_display("daily"), "Daily")
        self.assertEqual(i18n.skin_display("milk"), "Milk")
        self.assertEqual(i18n.priority_name(1), "High")
        i18n.set_lang("zh")
        self.assertEqual(i18n.skin_display("milk"), "奶糖")

    def test_display_functions_follow_lang(self):
        self.assertEqual(i18n.label_display("red"), "红色")
        i18n.set_lang("en")
        self.assertEqual(i18n.label_display("red"), "Red")
        self.assertEqual(i18n.repeat_display("daily"), "Daily")
        self.assertEqual(i18n.skin_display("milk"), "Milk")
        self.assertEqual(i18n.priority_name(1), "High")
        i18n.set_lang("zh")
        self.assertEqual(i18n.skin_display("milk"), "奶糖")

    def test_ui_skin_names_have_entries_in_both_langs(self):
        """F-01：UI_SKINS 每套皮肤的中英文名都有着落

        英文界面下五枚皮肤按钮整排露中文即双语宣称失效；词条缺失时
        skin_display 退 key——护栏先在词表层面挡住。
        """
        for key, spec in AppConfig.UI_SKINS.items():
            zh_name = spec.get("name", "")
            self.assertTrue(zh_name, f"UI_SKINS[{key}] 缺中文名")
            self.assertEqual(i18n.skin_display(key), zh_name)
            i18n.set_lang("en")
            en_name = i18n.skin_display(key)
            i18n.set_lang("zh")
            self.assertNotEqual(en_name, key,
                                f"UI_SKINS[{key}] 缺英文词条（退回了 key）")
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in en_name),
                             f"英文皮肤名仍含中文：{en_name}")

    def test_skin_key_sets_have_english_entries(self):
        """F-13：桌宠 SKIN_NAMES 与视觉 UI_SKINS 的键集都在 _SKIN_EN 有英文

        键集一致性：删掉一侧词条（或新增皮肤漏登记）立刻红——
        skin_display 的英文分支依赖这张表，缺键退中文。
        """
        missing = [k for k in AppConfig.SKIN_NAMES if k not in i18n._SKIN_EN]
        self.assertEqual(missing, [],
                         f"桌宠皮肤缺英文词条：{missing}")
        missing_ui = [k for k in AppConfig.UI_SKINS
                      if k not in i18n._SKIN_EN]
        self.assertEqual(missing_ui, [],
                         f"视觉皮肤缺英文词条：{missing_ui}")
        # 反向：_SKIN_EN 里的键必须是真实存在的皮肤（拼错/删皮肤后残留）
        valid = set(AppConfig.SKIN_NAMES) | set(AppConfig.UI_SKINS)
        stray = [k for k in i18n._SKIN_EN if k not in valid]
        self.assertEqual(stray, [],
                         f"_SKIN_EN 存在指向不存在皮肤的词条：{stray}")


class LanguagePrefTest(unittest.TestCase):
    def test_get_language_detects_without_record(self):
        """无记录时按系统语言探测（不写盘）"""
        import app.i18n as m
        with patch.object(m, "detect_language", return_value="en"):
            self.assertEqual(AppConfig.get_language(), "en")

    def test_save_and_get_language(self):
        AppConfig.save_language("en")
        self.assertEqual(AppConfig.get_language(), "en")
        AppConfig.save_language("zh")
        self.assertEqual(AppConfig.get_language(), "zh")

    def test_detect_language_by_locale(self):
        """按 QLocale 探测：zh_CN → zh，en_US → en"""
        from PySide6.QtCore import QLocale
        with patch.object(QLocale, "system", return_value=QLocale("zh_CN")):
            self.assertEqual(i18n.detect_language(), "zh")
        with patch.object(QLocale, "system", return_value=QLocale("en_US")):
            self.assertEqual(i18n.detect_language(), "en")


class TranslationCoverageTest(unittest.TestCase):
    """每条 tr("中文…") 字面量都必须在 _zh_en 里有逐字相同的词条

    这是本文件里唯一会遍历全项目源码的用例：词典漏条目不会报错，
    只会在英文界面悄悄显示中文，所以只能靠静态比对兜住。
    """

    def test_every_tr_literal_is_in_dictionary(self):
        missing: dict[str, list[tuple[int, str]]] = {}
        total = 0
        for path in sorted(_APP_DIR.rglob("*.py")):
            rel = path.relative_to(_ROOT)
            for lineno, text in _tr_literals(path):
                total += 1
                if text not in i18n._zh_en:
                    missing.setdefault(str(rel), []).append((lineno, text))

        # 扫描本身失效（比如 app/ 路径写错）时不能"零缺失"地通过
        self.assertGreater(
            total, 400, f"只扫到 {total} 条 tr() 中文字面量，扫描规则可能失效")

        if missing:
            detail = "\n".join(
                f"  {f}:{ln}  {text!r}"
                for f, items in sorted(missing.items())
                for ln, text in items)
            self.fail(
                f"{total} 条 tr() 文案里有 {sum(map(len, missing.values()))} 条"
                "在 _zh_en 里找不到词条，英文界面会静默回退中文：\n"
                + detail
                + "\n（词典键必须与调用点文案逐字相同：全角/半角标点、"
                  "空格、换行与隐式拼接都要一致）")

    def test_scanner_reads_concatenated_and_skips_interpolation(self):
        """扫描规则自检：跨行拼接按合并后整条比对，f-string 不算字面量"""
        src = (
            'tr("标题不能" "为空")\n'
            'tr(f"动态 {x}")\n'
            'tr("OK")\n'
        )
        tmp = Path(tempfile.mkdtemp()) / "sample.py"
        tmp.write_text(src, encoding="utf-8")
        self.assertEqual(list(_tr_literals(tmp)), [(1, "标题不能为空")])
        self.assertIn("标题不能为空", i18n._zh_en)

    def test_zh_en_keys_are_unique(self):
        """F-05：_zh_en 词典键唯一（AST 数源码里的键，非运行时 dict）

        dict 字面量重复键 last-wins 静默覆盖：同一句中文两条不同译文，
        后写的悄悄赢，先写的成死码且无任何报警。
        """
        import ast
        dup: dict[str, int] = {}
        src = _I18N_PATH.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key in node.keys:
                if (isinstance(key, ast.Constant)
                        and isinstance(key.value, str)):
                    dup[key.value] = dup.get(key.value, 0) + 1
        repeated = {k: n for k, n in dup.items() if n > 1}
        self.assertEqual(
            repeated, {},
            "_zh_en 存在重复键（last-wins 静默覆盖），请合并：\n"
            + "\n".join(f"  {k!r} ×{n}" for k, n in sorted(repeated.items())))

    def test_no_dead_entries(self):
        """F-05 反向扫描：词典里没有从未被 tr() 引用的死词条

        死词条让双语维护翻倍：改文案的人以为还有别处在用。字符串拼接
        与 .format 拆分会让扫描误报——白名单登记并写明原因。
        """
        used = set()
        for path in sorted(_APP_DIR.rglob("*.py")):
            for _lineno, text in _tr_literals(path):
                used.add(text)
        # i18n.py 自身的 tr 调用与动态键（如 skin_display 走查表不走 tr）
        # 由扫描目标排除 app/views 等业务目录之外自动豁免；这里只扫
        # tr() 字面量口径，动态拼键的显示函数（label_display 等）不在内
        dead = sorted(k for k in i18n._zh_en if k not in used)
        whitelist = set(_DEAD_ENTRY_WHITELIST)
        real_dead = [k for k in dead if k not in whitelist]
        self.assertEqual(
            real_dead, [],
            "以下词条没有任何 tr() 调用点引用（死词条），请删除或恢复调用：\n"
            + "\n".join(f"  {k!r}" for k in real_dead))


if __name__ == "__main__":
    import unittest
    unittest.main()
