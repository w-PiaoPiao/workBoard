# -*- coding: utf-8 -*-
"""看板皮肤取值 + 整块样式表（自 board_view.py 纯移动拆出，A-4/4.1）

`_skin_colors` / `_shape` / `_list_font_family` / `badge_content` /
`_board_qss`：皮肤（AppConfig.UI_SKINS）与深浅色正交——同一皮肤有
light/dark 两份色表，造型（圆角/描边宽/字重/徽章形态/骨架）每皮肤一份。
这几个函数是看板侧**唯一**的取值入口，QSS 与自绘都从这里拿，否则会出
现"样式表是方角、色条裁剪还是圆角"这类半套皮肤。

`_board_qss` 整块只设在 BoardView 一个控件上（三层级联实测 300 卡主题
切换 285ms → 合并后一遍 polish），按 (mode, scale, skin) lru_cache。
"""

from functools import lru_cache

from app.config import AppConfig
from app.i18n import tr
from app.views import tokens
from app.views.theme import AppTheme, font_family_str


# ── 皮肤辅助：配色 / 造型 / 徽章形态 ────────────────────────────
#
# 皮肤（AppConfig.UI_SKINS）与深浅色正交：同一皮肤有 light/dark 两份色表，
# 造型（圆角 / 描边宽 / 字重 / 徽章形态 / 骨架）每皮肤一份。下面几个函数
# 是 board_view 里**唯一**的取值入口，QSS 与自绘都从这里拿，否则会出现
# "样式表是方角、色条裁剪还是圆角"这类半套皮肤。

# 卡片徽章 tone → (软底色键, 前景色键)
#
# 此前**所有 tone 共用一个 accent_soft 作底**、只用 `c[tone]` 换文字色，
# 于是红/橙/绿字全压在蓝色调底上：实测 warning 1.73:1、success 2.57:1、
# danger 3.34:1，11px 小字全线不达标；而且色相互相污染，截图里"已逾期"
# 和"有备注"看起来是同一枚灰蓝 chip——卡片信息行显得吵，根因就在这里。
# 现在每个 tone 一套底+前景，由 tests/test_contrast.py 逐对守住。
_BADGE_TONE_COLORS = {
    "danger": ("danger_soft", "danger_text"),
    "warning": ("warning_soft", "warning_text"),
    "success": ("success_soft", "success_text"),
    "accent": ("accent_soft", "accent_text"),
    "text_secondary": ("neutral_soft", "neutral_text"),
}


def _skin_colors(mode: str, skin: str | None = None) -> dict:
    """当前皮肤 + 深浅色的色表（缺皮肤/缺键时退回主表）"""
    key = AppTheme.skin() if skin is None else skin
    table = (AppConfig.UI_SKINS.get(key) or {}).get(mode)
    if isinstance(table, dict) and table:
        return table
    return AppConfig.DARK_COLORS if mode == "dark" else AppConfig.COLORS


def _shape(skin: str | None = None) -> dict:
    return AppTheme.shape() if skin is None else tokens.shape(skin)


def _list_font_family(sh: dict) -> str:
    """列头字体族：衬线皮肤用宋体栈（只上列头，正文仍无衬线）"""
    return font_family_str(mono=bool(sh.get("font_mono")),
                           serif=bool(sh.get("font_list_serif")))


# 徽章「行内文本」形态（等宽终端皮肤）的前缀符号：颜色已经承载语义，
# 前缀只是让一排徽章在等宽字体下仍有视觉锚点（`!` 告警 / `~` 注意 /
# `#` 归属 / `.` 中性）。取 ASCII 而不是 emoji：等宽与 emoji 混排会把
# 行高撑乱，且部分平台缺字形。
_BADGE_TEXT_PREFIX = {
    "danger": "!", "warning": "~", "success": "+", "accent": "#",
    "neutral": ".", "text_secondary": ".",
}


def badge_content(text: str, tone: str, sh: dict) -> str:
    """徽章最终显示文本（按皮肤形态决定是否加行内前缀）

    QSS 的 `::text` 伪元素在 Qt 里不生效，所以前缀只能落到标签文本上。
    卡片内容指纹走 rebuild，切皮肤时由 BoardView 清指纹触发重建，
    不会残留"切完皮肤前缀还在/不见"的半截状态。
    """
    if sh.get("badge_style") == "text":
        return f"{_BADGE_TEXT_PREFIX.get(tone, '.')}{text}"
    return text


@lru_cache(maxsize=16)
def _board_qss(mode: str, scale: str = "normal",
               skin: str | None = None) -> str:
    """看板整块样式表（按主题模式 + 界面密度 + 皮肤缓存）

    整块只设在 BoardView 一个控件上。此前逐列/逐卡各自 setStyleSheet，
    嵌套设置会让同一批子控件被反复 re-polish：三层级联实测 300 张卡片
    主题切换 285ms，合并为单次设置后只剩一遍 polish。
    配色随主题变，故按 mode 缓存字符串，避免每次切换重新拼接。
    密度档位（scale）也必须进缓存键：QSS 里的字号/间距/圆角都是生成时
    焊死的数值，只按 mode 缓存会让切档后仍拿到旧样式表。皮肤（skin）
    同理——它决定色表、圆角阶梯与描边宽度，缓存键漏了它就会切皮肤不生效。
    """
    c = _skin_colors(mode, skin)
    sh = _shape(skin)
    R = sh["radii"]
    bw = sh["border_width"]
    # 选中/拖放强调态的边框：至少 2px（比悬停重的强调），随皮肤再增粗
    sel_bw = max(2, bw)
    # 徽章形态（皮肤决定）：pill 药丸 / outline 描边药丸 / bar 与 text 无底。
    #
    # 无底形态是**故意**不做成"色底药丸"的：现在的平感有一半来自"每张卡
    # 一排等重的淡色药丸"。bar 用一根 2×10 的竖线当色标（自绘，见
    # CardWidget.paintEvent），text 则完全靠等宽字形与前缀符号。
    badge_style = sh.get("badge_style", "pill")
    badge_radius = f'border-radius: {R["chip"]}px;'
    if badge_style in ("bar", "text"):
        # 无底：透明 + 不描边；竖线由 CardWidget.paintEvent 画
        badge_radius = "border-radius: 0;"
        badge_base = "QLabel#cardBadge { background: transparent; border: none; padding: 0; }"
    elif badge_style == "outline":
        badge_base = ('QLabel#cardBadge {\n'
                      f'    background: {c["neutral_soft"]};\n'
                      f'    color: {c["neutral_text"]};\n'
                      f'    border: 1.6px solid {c["text_primary"]};\n'
                      f'    {badge_radius}\n'
                      f'    {tokens.pad(1, 5)};\n'
                      f'    {tokens.font_css(AppConfig.UI_FONT_CAPTION)};\n'
                      '}')
    else:
        # 兜底规则先给"药丸"外形：meta_items 里若出现映射表之外的 tone
        # （此前 success 就是漏网的那个，徽章退化成一行裸文字、连内边距都没了），
        # 至少形状还在，不会让信息行错位。
        badge_base = ('QLabel#cardBadge {\n'
                      f'    background: {c["neutral_soft"]};\n'
                      f'    color: {c["neutral_text"]};\n'
                      f'    {badge_radius}\n'
                      f'    {tokens.pad(2, 6)};\n'
                      f'    {tokens.font_css(AppConfig.UI_FONT_CAPTION)};\n'
                      '}')
    badge_rules = "\n".join([
        badge_base,
        *(
            f'QLabel#cardBadge[tone="{tone}"] {{\n'
            f'    color: {c[text]};\n'
            + ("" if badge_style in ("bar", "text") else
               f'    background: {c[soft]};\n')
            + '}'
            for tone, (soft, text) in _BADGE_TONE_COLORS.items()
        ),
    ])
    # 列头字体（衬线皮肤）/ 添加按钮描边形态（虚线占位 vs 无框加号）
    list_family = _list_font_family(sh)
    dash = "dashed" if sh["add_button_dashed"] else "none"
    return f"""
        /* ── 工具条 ── */
        QLabel#boardTitle {{
            {tokens.font_css(AppConfig.UI_FONT_DISPLAY)};
            font-weight: bold;
            color: {c['text_primary']};
            background: transparent;
        }}
        QPushButton#boardTitleBtn {{
            {tokens.font_css(AppConfig.UI_FONT_DISPLAY)};
            font-weight: bold;
            color: {c['text_primary']};
            background: transparent;
            border: none;
            border-radius: {R['control']}px;
            {tokens.pad(3, 8)};
        }}
        QPushButton#boardTitleBtn:hover {{
            background: {c['glass']};
        }}
        QFrame#selectionBar {{
            background: {c['glass']};
            border: {bw}px solid {c['border']};
            border-radius: {R['panel']}px;
        }}
        QLabel#selCount {{
            color: {c['text_primary']};
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
            font-weight: bold;
            background: transparent;
        }}
        QLabel#boardStats {{
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
            color: {c['text_primary']};
            background: {c['glass']};
            border-radius: {R['control']}px;
            {tokens.pad(3, 10)};
        }}
        QPushButton#boardThemeBtn {{
            background: {c['glass']};
            border: none;
            border-radius: {tokens.circle_radius(tokens.size(34))}px;
            color: {c['text_primary']};
        }}
        QPushButton#boardThemeBtn:hover {{
            background: {c['glass_hover']};
        }}
        QPushButton#boardThemeBtn:pressed {{
            background: {c['accent_soft']};
        }}
        QPushButton#boardThemeBtn:focus {{
            border: {tokens.FOCUS_RING_WIDTH}px solid {c['focus_ring']};
        }}
        QPushButton#boardCollapseBtn {{
            background: {c['glass']};
            border: none;
            border-radius: {tokens.circle_radius(tokens.size(34))}px;
            font-weight: bold;
            color: {c['text_primary']};
        }}
        QPushButton#boardCollapseBtn:hover {{
            background: {c['glass_hover']};
        }}
        QPushButton#boardCollapseBtn:pressed {{
            background: {c['accent_soft']};
        }}
        QPushButton#boardCollapseBtn:focus {{
            border: {tokens.FOCUS_RING_WIDTH}px solid {c['focus_ring']};
        }}
        QPushButton#boardToolBtn {{
            /* 皮肤决定工具栏按钮是"玻璃面"还是"描边按钮"：editorial /
               terminal / brutal 用描边，warm / frosted 保留玻璃。玻璃底在
               纸色板上会糊成一片，描边则在同一张纸上就能立住层级。 */
            background: {c['glass'] if sh['toolbar_button'] == 'glass' else 'transparent'};
            /* transparent 而非 none：给 :focus 留出边框位，否则加焦点环时
               按钮会因多出 1.5px 边框而抖一下 */
            border: 1.5px solid {c['border'] if sh['toolbar_button'] == 'outline' else 'transparent'};
            border-radius: {R['control']}px;
            {tokens.pad(5, 10)};
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
            font-weight: {700 if sh['toolbar_button'] == 'outline' else 400};
            color: {c['text_primary']};
        }}
        QPushButton#boardToolBtn:hover {{
            background: {c['glass_hover'] if sh['toolbar_button'] == 'glass' else c['mask_hover']};
        }}
        /* 按下态：此前只有 :hover，点归档/导出/今日/主题都没有按压反馈，
           按钮要等面板弹出来才"证明"点到了 */
        QPushButton#boardToolBtn:pressed {{
            background: {c['accent_soft']};
        }}
        /* 焦点环：这些按钮的 border 原是 none，全局 QPushButton:focus 够不到，
           必须逐个补——否则键盘 Tab 过工具栏完全看不出焦点在哪 */
        QPushButton#boardToolBtn:focus {{
            border: {tokens.FOCUS_RING_WIDTH}px solid {c['focus_ring']};
        }}
        QPushButton#boardToolBtn:checked {{
            background: {c['accent']};
            color: {c['accent_on']};
        }}
        /* 卡片拖到工具按钮上（归档 / 今日）：松手就执行。
           此前与 :checked 像素完全一致——"筛选已开启"与"松手就落这里"
           是两件事却长得一样，同时成立时无法分辨。改用虚线边框区分。 */
        QPushButton#boardToolBtn[dropTarget="true"] {{
            background: {c['accent']};
            color: {c['accent_on']};
            border: 1.5px dashed {c['accent_soft']};
        }}
        /* 搜索框：与工具按钮同一玻璃面，不再是一整条纯白 */
        QLineEdit#boardSearch {{
            background: {c['glass']};
            border: 1px solid transparent;
            border-radius: {R['control']}px;
            {tokens.pad_preset(AppConfig.UI_PAD_INPUT)};
            color: {c['text_primary']};
        }}
        /* 聚焦态必须自设：id 选择器优先级高于全局 QLineEdit:focus，
           不写这条则聚焦边框被吃掉、看不出光标在框内 */
        QLineEdit#boardSearch:focus {{
            background: {c['glass_hover']};
            border: 1.5px solid {c['accent']};
        }}
        /* 列尾「+ 添加卡片」：虚线占位框（该位置本来就该"待填"） */
        QPushButton#addBoardBtn {{
            background: transparent;
            color: {c['text_secondary']};
            border: 1.5px {dash} {c['border']};
            border-radius: {R['control']}px;
            {tokens.pad_all(7)};
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
        }}
        QPushButton#addBoardBtn:hover {{
            background: {c['accent_soft']};
            color: {c['accent']};
            border: 1.5px {dash} {c['accent']};
        }}
        /* 工具栏「+ 添加列表」：同排全是实心玻璃按钮，虚线版在渐变背景上
           会被读成"禁用"（它正下方的空看板引导又指着它） */
        QPushButton#addBoardBtn[variant="toolbar"] {{
            background: {c['glass']};
            color: {c['text_primary']};
            border: none;
            border-radius: {R['control']}px;
            {tokens.pad(5, 10)};
        }}
        QPushButton#addBoardBtn[variant="toolbar"]:hover {{
            background: {c['glass_hover']};
            color: {c['accent']};
            border: none;
        }}
        /* 空看板引导面板：说明 + 可直接点的创建入口。
           此前是一句不可点击的文字，且要按工具栏收纳状态改写文案。 */
        QFrame#emptyBoardPanel {{
            background: {c['glass_hover']};
            border: {bw}px solid {c['border']};
            border-radius: {R['panel']}px;
        }}
        QLabel#emptyBoardTitle {{
            {tokens.font_css(AppConfig.UI_FONT_TITLE)};
            font-weight: bold;
            color: {c['text_primary']};
            background: transparent;
        }}
        QLabel#emptyBoardSub {{
            {tokens.font_css(AppConfig.UI_FONT_BODY)};
            color: {c['text_secondary']};
            background: transparent;
        }}
        QPushButton#emptyCtaBtn {{
            background: {c['accent']};
            color: {c['accent_on']};
            border: 1.5px solid transparent;
            border-radius: {R['control']}px;
            {tokens.pad(7, 22)};
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
            font-weight: bold;
        }}
        QPushButton#emptyCtaBtn:hover {{ background: {c['accent_hover']}; }}
        QPushButton#emptyCtaBtn:pressed {{ background: {c['accent_hover']}; }}
        QPushButton#emptyCtaBtn:focus {{
            border: {tokens.FOCUS_RING_WIDTH}px solid {c['focus_ring']};
        }}
        /* 旧的单行提示样式保留：外部仍有引用时不会变成裸文字 */
        QLabel#emptyBoardHint {{
            color: {c['hint_on_board']};
            {tokens.font_css(AppConfig.UI_FONT_TITLE)};
            background: transparent;
        }}

        /* ── 滚动区承载体 ── */
        QWidget#listsHost, QWidget#cardsHost {{
            background: transparent;
        }}
        QScrollArea#boardScroll, QScrollArea#columnScroll {{
            background: transparent;
        }}

        /* ── 列表列 ── */
        QFrame#listColumn {{
            background: {c['bg_panel']};
            border: {bw}px solid {c['border']};
            border-radius: {R['shell']}px;
        }}
        QFrame#listColumn[drop="true"] {{
            border: {sel_bw}px solid {c['accent']};
        }}
        /* 拖拽插入指示线：条高仅 3px，Qt 会把圆角夹到短边的一半
           （1.5px），所以写 2px 还是 6px 渲染完全一致，取最近的 chip 档 */
        QFrame#dropIndicator {{
            background: {c['accent']};
            border-radius: {R['chip']}px;
        }}
        QLabel#listTitle {{
            font-family: {list_family};
            {tokens.font_css(AppConfig.UI_FONT_TITLE)};
            /* 皮肤字重：瑞士排版靠"列头极重 + 标题中等"的排版反差立层级，
               宋体列头则不能上 800（笔画会糊成一块），所以走皮肤配置 */
            font-weight: {sh['list_weight']};
            {chr(10) + "            letter-spacing: " + str(sh['title_letter_spacing']) + "px;" if sh['title_letter_spacing'] else ""}
            color: {c['text_primary']};
            background: transparent;
        }}
        QLabel#listCount {{
            color: {c['text_secondary']};
            {tokens.font_css(AppConfig.UI_FONT_CAPTION)};
            background: {c['mask']};
            border-radius: {R['chip']}px;
            {tokens.pad(1, 7)};
        }}
        QLabel#columnHint {{
            /* 空列里唯一的文字（"还没有卡片，点击下方添加" / "没有匹配的卡片"），
               此前取 text_disabled 实测只有 1.87:1（浅）/ 2.60:1（深）——
               一个**禁用态**的色被当说明性文字用。 */
            color: {c['text_muted']};
            {tokens.font_css(AppConfig.UI_FONT_LABEL)};
            background: transparent;
        }}
        QPushButton#listCollapseBtn {{
            background: transparent;
            color: {c['text_secondary']};
            border: none;
            border-radius: {R['panel']}px;
            {tokens.font_css(AppConfig.UI_FONT_BODY)};
            padding: 0;
        }}
        QPushButton#listCollapseBtn[collapsed="true"] {{
            color: {c['text_primary']};
        }}
        QPushButton#listCollapseBtn:hover {{
            background: {c['mask_hover']};
            color: {c['text_primary']};
        }}
        QPushButton#headerMenuBtn {{
            background: transparent;
            border: none;
        }}
        QLineEdit#renameEdit {{
            background: {c['bg_card']};
            {tokens.font_css(AppConfig.UI_FONT_TITLE)};
            font-weight: bold;
            color: {c['text_primary']};
            padding: 0 {tokens.space(4)}px;
            border-radius: {R['chip']}px;
        }}

        /* ── 卡片 ── */
        /* 结构边框宽度跟随皮肤 border_width（与 theme.global_qss 同一约定）:
           brutal 的 2.5px 黑描边此前只落到全局 QSS,列/卡仍是 1px——
           皮肤规格里"粗描边"这一半在看板上失效。 */
        QFrame#cardFrame {{
            background: {c['bg_card']};
            border: {bw}px solid {c['border']};
            border-radius: {R['card']}px;
        }}
        QFrame#cardFrame:hover {{
            border: {bw}px solid {c['accent']};
        }}
        QFrame#cardFrame[selected="true"] {{
            border: {sel_bw}px solid {c['accent']};
            background: {c['bg_hover']};
        }}
        QLabel#cardTitle {{
            {tokens.font_css(AppConfig.UI_FONT_BODY)};
            font-weight: {sh['card_weight']};
            color: {c['text_primary']};
            background: transparent;
            border: none;
        }}
        QLabel#cardTitle[done="true"] {{
            color: {c['text_secondary']};
        }}
        /* 完成态刻意不加删除线（产品口径）：标题转次要色 + meta 行的
           「已完成」徽章就是全部区分。注意 Qt 的 QSS 其实**支持**删除线
           （text-decoration 会落到 QLabel 字体上，实测生效）——此前本规则
           里带着它，卡片拖进「已完成」列就被整行划掉，用户明确不要，
           别再带回来（tests/test_board_view.py 有回归断言）。 */
        QPushButton#cardDeleteBtn {{
            background: {c['mask']};
            color: {c['text_primary']};
            border: none;
            border-radius: {tokens.circle_radius(AppConfig.CARD_DELETE_BTN_H)}px;
            {tokens.font_css(AppConfig.UI_FONT_CAPTION)};
            font-weight: bold;
            padding: 0;
        }}
        QPushButton#cardDeleteBtn:hover {{
            background: {c['danger']};
            color: {c['danger_on']};
        }}
        {badge_rules}
    """

