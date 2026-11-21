# -*- coding: utf-8 -*-
"""AppConfig 的皮肤切片（自 config.py 纯移动拆出，F-08/4.4）

UI_SKINS（五套视觉皮肤全量色表与造型）、PET_SKINS（桌宠配色）、
SKIN_NAMES/SKIN_LABEL_COLORS 与 get/save_ui_skin、get/save_pet_skin。
AppConfig 继承本 Mixin——`AppConfig.UI_SKINS` 等类属性与 classmethod
经继承零改动可用，测试动态取表零改动。
"""

from __future__ import annotations

import json



class _SkinsMixinBase:
    """仅承载皮肤族成员；AppConfig 继承聚合"""


class SkinsMixin(_SkinsMixinBase):
    """皮肤色表 / 造型 / 偏好读写"""


    # ── 皮肤色表里的标签色（卡片左缘色条 / 对话框色块）──────────
    # 形状与 LABEL_COLORS 相同（key → (底, 前景)）。默认皮肤沿用主表；
    # 其余皮肤只调整"金色"到各自色系，保证色条不与底色打架。
    SKIN_LABEL_COLORS = {
        "editorial": {
            "light": {"blue": ("#E9EDFD", "#2547EB"), "green": ("#E2EFE9", "#0F6B45"),
                      "orange": ("#F1EBE0", "#7A5410"), "red": ("#F8E7E6", "#98321F"),
                      "purple": ("#ECE7F6", "#5B2BB5"), "teal": ("#E0F0EE", "#0C6B63")},
            "dark": {"blue": ("#242A40", "#9DB8FF"), "green": ("#1E332A", "#5FD59B"),
                     "orange": ("#33291C", "#F0C070"), "red": ("#3B2321", "#FFA096"),
                     "purple": ("#2E2742", "#C4A9FF"), "teal": ("#1C3234", "#5ED9CC")},
        },
        "warm": {
            "light": {"blue": ("#E3E7F2", "#2C4A8C"), "green": ("#E3EEE0", "#3F6B3A"),
                      "orange": ("#F6E3D5", "#9A3412"), "red": ("#F8E3DF", "#98321F"),
                      "purple": ("#EFE3EA", "#7A3557"), "teal": ("#DEEAE5", "#256B5E")},
            "dark": {"blue": ("#232C3E", "#A8BEE8"), "green": ("#2A3527", "#A9CF9E"),
                     "orange": ("#3A2A1E", "#E8A87C"), "red": ("#3E2621", "#F5ABA0"),
                     "purple": ("#33262C", "#DEA8C0"), "teal": ("#20302D", "#8FCDBF")},
        },
        "terminal": {
            "light": {"blue": ("#10202A", "#7FD8FF"), "green": ("#102A1A", "#3DFF9B"),
                      "orange": ("#2A2110", "#FFDD9E"), "red": ("#2A1414", "#FF9C95"),
                      "purple": ("#211A2A", "#D7A8FF"), "teal": ("#0F2422", "#6FE8D6")},
            "dark": {"blue": ("#0F1D26", "#7FD8FF"), "green": ("#102A1A", "#3DFF9B"),
                     "orange": ("#2A2110", "#FFDD9E"), "red": ("#2A1414", "#FF9C95"),
                     "purple": ("#1E1826", "#D7A8FF"), "teal": ("#0E211F", "#6FE8D6")},
        },
        "brutal": {
            "light": {"blue": ("#D6E4FF", "#14338F"), "green": ("#C8F7C5", "#1F6B2E"),
                      "orange": ("#FFE480", "#6B4E00"), "red": ("#FFD9E1", "#A3142B"),
                      "purple": ("#E4D6FF", "#4B2196"), "teal": ("#C9F2EE", "#0A5E58")},
            "dark": {"blue": ("#1E2A46", "#9FBBFF"), "green": ("#1E3A22", "#8FE89B"),
                     "orange": ("#3B3212", "#FFE480"), "red": ("#45222A", "#FF9AA5"),
                     "purple": ("#2E2046", "#C9A8FF"), "teal": ("#173634", "#7FE3DA")},
        },
        "frosted": {
            "light": {"blue": ("#E4E9FF", "#3B49B8"), "green": ("#E2F5ED", "#146C48"),
                      "orange": ("#FBF0DC", "#8A5A08"), "red": ("#FBE6E7", "#B2343A"),
                      "purple": ("#EFE8FC", "#5C34B0"), "teal": ("#DFF3F2", "#0B6660")},
            "dark": {"blue": ("#232B47", "#A9B4FF"), "green": ("#1E3A32", "#7FE3BC"),
                     "orange": ("#3A3020", "#F5CB84"), "red": ("#3E2326", "#FF9DA0"),
                     "purple": ("#2C2444", "#C7AEFF"), "teal": ("#1C3336", "#7FE3DA")},
        },
    }



    # ══════════════════════════════════════════════════════════
    # 视觉皮肤表
    # ══════════════════════════════════════════════════════════
    #
    # 结构：{key: {"name": 中文名, "light": 色表, "dark": 色表, "shape": 造型}}
    #
    # - 色表**键集合必须与 COLORS 完全一致**：`AppTheme.global_qss` /
    #   `_board_qss` 按固定键名插值，缺一个键就是运行期 KeyError 或空串
    #   （tests/test_ui_skins.py 有护栏）。
    # - 对比度（WCAG AA 4.5:1，11px 徽章是主要受害者）在起草时逐色算过；
    #   tests/test_contrast.py 会把本表全部组合再遍历一遍，不达标即红。
    # - 造型键见 `_skin_shape()`：圆角阶梯 / 字重 / 边框宽度 / 徽章形态 /
    #   骨架自绘方式 / 列表头字体。缺省值集中在 tokens._SHAPE_DEFAULTS。
    UI_SKINS = {
        # ── 默认：瑞士排版 · Editorial ────────────────────────
        # 反差来自**排版**：纸色底 + 墨黑字 + 单一电光蓝，圆角收到 4–6px，
        # 徽章去底条改"细竖线 + 文字"。
        "editorial": {
            "name": "瑞士排版",
            "light": {
                "bg_primary": "#F7F5F0",
                "bg_panel": "#FFFFFF",
                "bg_card": "#FFFFFF",
                "bg_hover": "#EFECE5",
                "text_primary": "#1A1A1A",
                "text_secondary": "#5A5A5A",
                "text_muted": "#5A5A5A",
                "text_disabled": "#A8A49B",
                "accent": "#2547EB",
                "accent_hover": "#1B3AD0",
                "accent_on": "#FFFFFF",
                "accent_text": "#2547EB",
                "accent_soft": "rgba(37, 71, 235, 0.10)",
                "success": "#1F6B45",
                "success_soft": "#E2EFE9",
                "success_text": "#0F6B45",
                "success_on": "#FFFFFF",
                "danger": "#B3261E",
                "danger_soft": "#F8E7E6",
                "danger_text": "#98321F",
                "danger_on": "#FFFFFF",
                "warning": "#8A5A00",
                "warning_soft": "#F1EBE0",
                "warning_text": "#7A5410",
                "warning_on": "#FFFFFF",
                "neutral_soft": "#F0EDE6",
                "neutral_text": "#5A5A5A",
                "focus_ring": "#2547EB",
                "border": "#E4E0D8",
                "board_bg_start": "#F7F5F0",
                "board_bg_mid": "#F7F5F0",
                "board_bg_end": "#F5F2EC",
                "glass": "rgba(255, 255, 255, 0.72)",
                "glass_hover": "rgba(255, 255, 255, 0.94)",
                "popover_bg": "#FFFFFF",
                "popover_border": "#D8D3C8",
                "popover_shadow": "#0F1621",
                "mask": "rgba(90, 80, 60, 0.09)",
                "mask_hover": "rgba(90, 80, 60, 0.18)",
                "scroll_handle": "rgba(120, 112, 96, 0.38)",
                "scroll_handle_hover": "rgba(120, 112, 96, 0.60)",
                "hint_on_board": "#5A5A5A",
            },
            "dark": {
                "bg_primary": "#15171A",
                "bg_panel": "#1D2024",
                "bg_card": "#23272C",
                "bg_hover": "#2B3036",
                "text_primary": "#EDEDEA",
                "text_secondary": "#B4B8BC",
                "text_muted": "#B4B8BC",
                "text_disabled": "#6A6F75",
                "accent": "#9DB8FF",
                "accent_hover": "#B9CCFF",
                "accent_on": "#0F1216",
                "accent_text": "#9DB8FF",
                "accent_soft": "rgba(157, 184, 255, 0.18)",
                "success": "#5FD59B",
                "success_soft": "#1D3529",
                "success_text": "#5FD59B",
                "success_on": "#0F1216",
                "danger": "#FF8A7F",
                "danger_soft": "#3B2321",
                "danger_text": "#FFA096",
                "danger_on": "#0F1216",
                "warning": "#F0C070",
                "warning_soft": "#3A3123",
                "warning_text": "#F5CF8C",
                "warning_on": "#0F1216",
                "neutral_soft": "#2A2E34",
                "neutral_text": "#B4B8BC",
                "focus_ring": "#9DB8FF",
                "border": "#2F343A",
                "board_bg_start": "#15171A",
                "board_bg_mid": "#171A1E",
                "board_bg_end": "#1A1D22",
                "glass": "rgba(255, 255, 255, 0.06)",
                "glass_hover": "rgba(255, 255, 255, 0.13)",
                "popover_bg": "#2A2E34",
                "popover_border": "#3B4148",
                "popover_shadow": "#000000",
                "mask": "rgba(255, 255, 255, 0.09)",
                "mask_hover": "rgba(255, 255, 255, 0.18)",
                "scroll_handle": "rgba(200, 200, 190, 0.30)",
                "scroll_handle_hover": "rgba(200, 200, 190, 0.50)",
                "hint_on_board": "#B4B8BC",
            },
            "shape": {
                "radii": {"shell": 4, "panel": 5, "card": 6, "control": 4, "pill": 4, "chip": 3},
                "border_width": 1,
                "card_weight": 600,
                "list_weight": 800,
                "title_weight": 800,
                "title_letter_spacing": 0,
                "badge_style": "bar",        # 无底：竖线 + 文字
                "board_chrome": "plain",     # plain = 纯色底
                "toolbar_button": "outline", # 透明 + 描边
                "add_button_dashed": True,
            },
        },

        # ── 暖纸手帐 · Warm Paper ────────────────────────────
        # 暖色纸底 + 陶土强调 + 大圆角；列头可选宋体（shape.font_list）。
        "warm": {
            "name": "暖纸手帐",
            "light": {
                "bg_primary": "#F2EDE3",
                "bg_panel": "#FBF8F2",
                "bg_card": "#FFFDF9",
                "bg_hover": "#EDE4D5",
                "text_primary": "#2B2421",
                "text_secondary": "#6B5F58",
                "text_muted": "#6B5F58",
                "text_disabled": "#B2A596",
                "accent": "#9A3412",
                "accent_hover": "#7E2A0E",
                "accent_on": "#FFFAF5",
                "accent_text": "#9A3412",
                "accent_soft": "#F5E9E3",
                "success": "#3F6B3A",
                "success_soft": "#E3EEE0",
                "success_text": "#3F6B3A",
                "success_on": "#FFFAF5",
                "danger": "#A3352C",
                "danger_soft": "#F8E3DF",
                "danger_text": "#98321F",
                "danger_on": "#FFFAF5",
                "warning": "#7D5A12",
                "warning_soft": "#F6EDD9",
                "warning_text": "#7D5A12",
                "warning_on": "#FFFAF5",
                "neutral_soft": "#EFE8DC",
                "neutral_text": "#6B5F58",
                "focus_ring": "#9A3412",
                "border": "#E6DED0",
                "board_bg_start": "#F2EDE3",
                "board_bg_mid": "#F1EBE0",
                "board_bg_end": "#EFE8DC",
                "glass": "rgba(251, 248, 242, 0.86)",
                "glass_hover": "#FBF8F2",
                "popover_bg": "#FFFDF9",
                "popover_border": "#D9CDBA",
                "popover_shadow": "#2B1E14",
                "mask": "rgba(107, 85, 60, 0.09)",
                "mask_hover": "rgba(107, 85, 60, 0.17)",
                "scroll_handle": "rgba(140, 112, 80, 0.38)",
                "scroll_handle_hover": "rgba(140, 112, 80, 0.60)",
                "hint_on_board": "#6B5F58",
            },
            "dark": {
                # 暖黑而不是冷黑：底与卡都带一点红棕，深色下也是"纸"不是"屏幕"
                "bg_primary": "#1A1614",
                "bg_panel": "#241E1A",
                "bg_card": "#2C2521",
                "bg_hover": "#382F29",
                "text_primary": "#F2E9DE",
                "text_secondary": "#C0B0A2",
                "text_muted": "#C0B0A2",
                "text_disabled": "#7A6C60",
                "accent": "#E8A87C",
                "accent_hover": "#F2BC94",
                "accent_on": "#1A1614",
                "accent_text": "#E8A87C",
                "accent_soft": "rgba(232, 168, 124, 0.18)",
                "success": "#A9CF9E",
                "success_soft": "#2A3527",
                "success_text": "#A9CF9E",
                "success_on": "#1A1614",
                "danger": "#F09A8E",
                "danger_soft": "#3E2621",
                "danger_text": "#F5ABA0",
                "danger_on": "#1A1614",
                "warning": "#E9C079",
                "warning_soft": "#3A2F1F",
                "warning_text": "#EFCB8C",
                "warning_on": "#1A1614",
                "neutral_soft": "#332B26",
                "neutral_text": "#C0B0A2",
                "focus_ring": "#E8A87C",
                "border": "#3B322C",
                "board_bg_start": "#1A1614",
                "board_bg_mid": "#1C1815",
                "board_bg_end": "#1F1A17",
                "glass": "rgba(255, 240, 225, 0.07)",
                "glass_hover": "rgba(255, 240, 225, 0.14)",
                "popover_bg": "#332B26",
                "popover_border": "#4A3E36",
                "popover_shadow": "#000000",
                "mask": "rgba(255, 235, 215, 0.09)",
                "mask_hover": "rgba(255, 235, 215, 0.18)",
                "scroll_handle": "rgba(220, 190, 160, 0.32)",
                "scroll_handle_hover": "rgba(220, 190, 160, 0.52)",
                "hint_on_board": "#C0B0A2",
            },
            "shape": {
                "radii": {"shell": 16, "panel": 14, "card": 12, "control": 10, "pill": 10, "chip": 6},
                "border_width": 1,
                "card_weight": 500,
                "list_weight": 700,
                "title_weight": 800,
                "title_letter_spacing": 0,
                # 中文衬线：列头用宋体，和"纸/手帐"同一语言。
                # 衬线只上列头，正文仍是无衬线——长时间阅读正文用宋体会累。
                "font_list_serif": True,
                "badge_style": "pill",
                "board_chrome": "plain",
                "toolbar_button": "glass",
                "add_button_dashed": True,
            },
        },

        # ── 等宽终端 · Terminal ──────────────────────────────
        # 只做深色（终端肤色的意义就在暗底荧光），所以 light 也带暗底。
        # 造型上零圆角 + 1px 线框 + 徽章写成行内文本。
        "terminal": {
            "name": "等宽终端",
            "light": {
                "bg_primary": "#0D110D",
                "bg_panel": "#111711",
                "bg_card": "#0F150F",
                "bg_hover": "#162016",
                "text_primary": "#D7F5DC",
                "text_secondary": "#9FC9A8",
                "text_muted": "#9FC9A8",
                "text_disabled": "#5E7A6A",
                "accent": "#3DFF9B",
                "accent_hover": "#6CFFB6",
                "accent_on": "#0D110D",
                "accent_text": "#3DFF9B",
                "accent_soft": "rgba(61, 255, 155, 0.12)",
                "success": "#3DFF9B",
                "success_soft": "#102A1A",
                "success_text": "#3DFF9B",
                "success_on": "#0D110D",
                "danger": "#FF9C95",
                "danger_soft": "#2A1414",
                "danger_text": "#FF9C95",
                "danger_on": "#0D110D",
                "warning": "#FFDD9E",
                "warning_soft": "#2A2110",
                "warning_text": "#FFDD9E",
                "warning_on": "#0D110D",
                "neutral_soft": "#162016",
                "neutral_text": "#A8D2B0",
                "focus_ring": "#3DFF9B",
                "border": "#203020",
                "board_bg_start": "#0D110D",
                "board_bg_mid": "#0D110D",
                "board_bg_end": "#0E120E",
                "glass": "rgba(61, 255, 155, 0.06)",
                "glass_hover": "rgba(61, 255, 155, 0.12)",
                "popover_bg": "#111711",
                "popover_border": "#2A3F2A",
                "popover_shadow": "#000000",
                "mask": "rgba(61, 255, 155, 0.10)",
                "mask_hover": "rgba(61, 255, 155, 0.20)",
                "scroll_handle": "rgba(61, 255, 155, 0.28)",
                "scroll_handle_hover": "rgba(61, 255, 155, 0.48)",
                "hint_on_board": "#9FC9A8",
            },
            "dark": {
                "bg_primary": "#0B0E0B",
                "bg_panel": "#101510",
                "bg_card": "#0E140E",
                "bg_hover": "#152015",
                "text_primary": "#D7F5DC",
                "text_secondary": "#A8D2B0",
                "text_muted": "#A8D2B0",
                "text_disabled": "#5E7A6A",
                "accent": "#3DFF9B",
                "accent_hover": "#6CFFB6",
                "accent_on": "#0B0E0B",
                "accent_text": "#3DFF9B",
                "accent_soft": "rgba(61, 255, 155, 0.12)",
                "success": "#3DFF9B",
                "success_soft": "#102A1A",
                "success_text": "#3DFF9B",
                "success_on": "#0B0E0B",
                "danger": "#FF9C95",
                "danger_soft": "#2A1414",
                "danger_text": "#FF9C95",
                "danger_on": "#0B0E0B",
                "warning": "#FFDD9E",
                "warning_soft": "#2A2110",
                "warning_text": "#FFDD9E",
                "warning_on": "#0B0E0B",
                "neutral_soft": "#152015",
                "neutral_text": "#A8D2B0",
                "focus_ring": "#3DFF9B",
                "border": "#1E2E1E",
                "board_bg_start": "#0B0E0B",
                "board_bg_mid": "#0C100C",
                "board_bg_end": "#0D110D",
                "glass": "rgba(61, 255, 155, 0.05)",
                "glass_hover": "rgba(61, 255, 155, 0.11)",
                "popover_bg": "#101510",
                "popover_border": "#2A3F2A",
                "popover_shadow": "#000000",
                "mask": "rgba(61, 255, 155, 0.10)",
                "mask_hover": "rgba(61, 255, 155, 0.20)",
                "scroll_handle": "rgba(61, 255, 155, 0.28)",
                "scroll_handle_hover": "rgba(61, 255, 155, 0.48)",
                "hint_on_board": "#A8D2B0",
            },
            "shape": {
                "radii": {"shell": 0, "panel": 0, "card": 0, "control": 0, "pill": 0, "chip": 0},
                "border_width": 1,
                "card_weight": 500,
                "list_weight": 700,
                "title_weight": 700,
                "title_letter_spacing": 0.4,
                "font_mono": True,           # 等宽字体（中文回退无衬线）
                "badge_style": "text",       # 前缀符号 + 文字，无底
                "board_chrome": "grid",      # 板底画 64px 网格
                "toolbar_button": "outline",
                "add_button_dashed": False,  # `> + 添加卡片 _`
                "check_style": "square",
            },
        },

        # ── 新粗野主义 · Neubrutalism ────────────────────────
        # 2.5px 黑描边 + 右下 5px 硬投影 + 高饱和列头色块。
        # Qt 没有 box-shadow：硬投影走 CardWidget/ListColumn 的 paintEvent
        # 自绘（不用 QGraphicsDropShadowEffect，见 motion.py 的性能实测）。
        "brutal": {
            "name": "新粗野主义",
            "light": {
                "bg_primary": "#FFFBEB",
                "bg_panel": "#FFFFFF",
                "bg_card": "#FFFFFF",
                "bg_hover": "#FFF3C4",
                "text_primary": "#111111",
                "text_secondary": "#3D3D3D",
                "text_muted": "#4A4A4A",
                "text_disabled": "#8A8A8A",
                "accent": "#FF4D6D",
                "accent_hover": "#FF6B85",
                "accent_on": "#111111",
                "accent_text": "#B3123A",
                "accent_soft": "#FFD9E1",
                "success": "#3E9B4F",
                "success_soft": "#C8F7C5",
                "success_text": "#1F6B2E",
                "success_on": "#111111",
                "danger": "#E2384F",
                "danger_soft": "#FFD9E1",
                "danger_text": "#A3142B",
                "danger_on": "#111111",
                "warning": "#B58A00",
                "warning_soft": "#FFE480",
                "warning_text": "#6B4E00",
                "warning_on": "#111111",
                "neutral_soft": "#EFEFEF",
                "neutral_text": "#2B2B2B",
                "focus_ring": "#2547EB",
                "border": "#111111",
                "board_bg_start": "#FFFBEB",
                "board_bg_mid": "#FFFBEB",
                "board_bg_end": "#FFF8E1",
                "glass": "rgba(255, 255, 255, 0.78)",
                "glass_hover": "rgba(255, 255, 255, 0.95)",
                "popover_bg": "#FFFFFF",
                "popover_border": "#111111",
                "popover_shadow": "#111111",
                "mask": "rgba(17, 17, 17, 0.08)",
                "mask_hover": "rgba(17, 17, 17, 0.16)",
                "scroll_handle": "rgba(17, 17, 17, 0.35)",
                "scroll_handle_hover": "rgba(17, 17, 17, 0.55)",
                "hint_on_board": "#4A4A4A",
            },
            "dark": {
                # 暗底版：黑描边换成浅描边，硬投影换成亮投影
                "bg_primary": "#141414",
                "bg_panel": "#1D1D1D",
                "bg_card": "#232323",
                "bg_hover": "#2E2E2E",
                "text_primary": "#F5F0E1",
                "text_secondary": "#C9C4B6",
                "text_muted": "#C9C4B6",
                "text_disabled": "#7A7568",
                "accent": "#FF6B85",
                "accent_hover": "#FF8B9F",
                "accent_on": "#141414",
                "accent_text": "#FF8B9F",
                "accent_soft": "#4A2028",
                "success": "#6FDB7E",
                "success_soft": "#1E3A22",
                "success_text": "#8FE89B",
                "success_on": "#141414",
                "danger": "#FF7A8A",
                "danger_soft": "#45222A",
                "danger_text": "#FF9AA5",
                "danger_on": "#141414",
                "warning": "#FFD43B",
                "warning_soft": "#3B3212",
                "warning_text": "#FFE480",
                "warning_on": "#141414",
                "neutral_soft": "#2C2C2C",
                "neutral_text": "#E5E0D2",
                "focus_ring": "#8FB4FF",
                "border": "#EDE8DA",
                "board_bg_start": "#141414",
                "board_bg_mid": "#161616",
                "board_bg_end": "#191919",
                "glass": "rgba(255, 255, 255, 0.07)",
                "glass_hover": "rgba(255, 255, 255, 0.14)",
                "popover_bg": "#232323",
                "popover_border": "#EDE8DA",
                "popover_shadow": "#000000",
                "mask": "rgba(255, 255, 255, 0.10)",
                "mask_hover": "rgba(255, 255, 255, 0.20)",
                "scroll_handle": "rgba(240, 235, 220, 0.30)",
                "scroll_handle_hover": "rgba(240, 235, 220, 0.50)",
                "hint_on_board": "#C9C4B6",
            },
            "shape": {
                "radii": {"shell": 0, "panel": 0, "card": 0, "control": 2, "pill": 2, "chip": 3},
                "border_width": 2.5,
                "card_weight": 600,
                "list_weight": 800,
                "title_weight": 800,
                "title_letter_spacing": 0,
                "badge_style": "outline",    # 1.6px 描边药丸
                "board_chrome": "dots",      # 板底撒点（纸感）
                "toolbar_button": "outline",
                "hard_shadow": 5,            # 右下硬投影偏移（px），0 = 无
                "check_style": "square",
            },
        },

        # ── 玻璃拟态 · Frosted ───────────────────────────────
        # 面板半透明 + 1px 亮边 + 板底冷色渐变。**卡片保持不透明**：
        # notes_popover 的结论是浮层必须不透明否则文字叠影；桌面看板背后
        # 随时是别的窗口，卡片透过去会直接读不清。只有大面板透。
        "frosted": {
            "name": "玻璃拟态",
            "light": {
                "bg_primary": "#E9EEF9",
                "bg_panel": "rgba(255, 255, 255, 0.72)",
                "bg_card": "#FFFFFF",
                "bg_hover": "#F1F4FC",
                "text_primary": "#20232B",
                "text_secondary": "#5B6070",
                "text_muted": "#5B6070",
                "text_disabled": "#A6ABBA",
                "accent": "#5E6AD2",
                "accent_hover": "#4C58C4",
                "accent_on": "#FFFFFF",
                "accent_text": "#4450B8",
                "accent_soft": "rgba(94, 106, 210, 0.13)",
                "success": "#1F9D6B",
                "success_soft": "rgba(31, 157, 107, 0.14)",
                "success_text": "#146C48",
                "success_on": "#FFFFFF",
                "danger": "#D6454B",
                "danger_soft": "rgba(214, 69, 75, 0.12)",
                "danger_text": "#B2343A",
                "danger_on": "#FFFFFF",
                "warning": "#A8710E",
                "warning_soft": "rgba(214, 146, 20, 0.16)",
                "warning_text": "#8A5A08",
                "warning_on": "#FFFFFF",
                "neutral_soft": "rgba(35, 40, 60, 0.07)",
                "neutral_text": "#5B6070",
                "focus_ring": "#5E6AD2",
                "border": "rgba(255, 255, 255, 0.85)",
                "board_bg_start": "#EEF3FF",
                "board_bg_mid": "#F1EFFB",
                "board_bg_end": "#F7EFF8",
                "glass": "rgba(255, 255, 255, 0.55)",
                "glass_hover": "rgba(255, 255, 255, 0.82)",
                "popover_bg": "#FFFFFF",
                "popover_border": "rgba(160, 170, 200, 0.45)",
                "popover_shadow": "#2A3150",
                "mask": "rgba(35, 40, 60, 0.07)",
                "mask_hover": "rgba(35, 40, 60, 0.14)",
                "scroll_handle": "rgba(94, 106, 210, 0.28)",
                "scroll_handle_hover": "rgba(94, 106, 210, 0.48)",
                "hint_on_board": "#5B6070",
            },
            "dark": {
                "bg_primary": "#141824",
                "bg_panel": "rgba(40, 46, 66, 0.72)",
                "bg_card": "#262C3D",
                "bg_hover": "#303749",
                "text_primary": "#EDF0FA",
                "text_secondary": "#B3BBD2",
                "text_muted": "#B3BBD2",
                "text_disabled": "#6C7489",
                "accent": "#93A0FF",
                "accent_hover": "#AFB9FF",
                "accent_on": "#141824",
                "accent_text": "#A9B4FF",
                "accent_soft": "rgba(147, 160, 255, 0.20)",
                "success": "#5FD9A5",
                "success_soft": "rgba(95, 217, 165, 0.18)",
                "success_text": "#7FE3BC",
                "success_on": "#141824",
                "danger": "#FF8589",
                "danger_soft": "rgba(255, 133, 137, 0.16)",
                "danger_text": "#FF9DA0",
                "danger_on": "#141824",
                "warning": "#F0BC66",
                "warning_soft": "rgba(240, 188, 102, 0.16)",
                "warning_text": "#F5CB84",
                "warning_on": "#141824",
                "neutral_soft": "rgba(255, 255, 255, 0.08)",
                "neutral_text": "#B3BBD2",
                "focus_ring": "#93A0FF",
                "border": "rgba(255, 255, 255, 0.14)",
                "board_bg_start": "#11141E",
                "board_bg_mid": "#151926",
                "board_bg_end": "#1A1526",
                "glass": "rgba(255, 255, 255, 0.08)",
                "glass_hover": "rgba(255, 255, 255, 0.15)",
                "popover_bg": "#2A3042",
                "popover_border": "rgba(255, 255, 255, 0.20)",
                "popover_shadow": "#000000",
                "mask": "rgba(255, 255, 255, 0.09)",
                "mask_hover": "rgba(255, 255, 255, 0.18)",
                "scroll_handle": "rgba(200, 208, 240, 0.30)",
                "scroll_handle_hover": "rgba(200, 208, 240, 0.50)",
                "hint_on_board": "#B3BBD2",
            },
            "shape": {
                "radii": {"shell": 18, "panel": 16, "card": 14, "control": 10, "pill": 10, "chip": 8},
                "border_width": 1,
                "card_weight": 500,
                "list_weight": 700,
                "title_weight": 700,
                "title_letter_spacing": 0,
                "badge_style": "pill",
                "board_chrome": "glow",      # 板底三团柔光
                "toolbar_button": "glass",
                "add_button_dashed": True,
            },
        },
    }



    # ── 桌宠皮肤（key → 配色；全部 RGBA 元组，QColor(*value) 使用）──
    PET_SKINS = {
        "milk": {   # 默认：奶白 + 黄油耳朵
            "name": "奶糖",
            "body_top": (255, 247, 234, 255),
            "body_bottom": (255, 227, 194, 255),
            "outline": (138, 90, 43, 255),
            "ear_inner": (255, 184, 77, 255),
            "belly": (255, 255, 255, 130),
            "blush": (255, 150, 140, 90),
            "eye": (59, 42, 26, 255),
            "sweat": (150, 205, 255, 200),
        },
        "snow": {   # 雪兔：白 + 粉耳
            "name": "雪团",
            "body_top": (255, 255, 255, 255),
            "body_bottom": (238, 244, 250, 255),
            "outline": (122, 138, 158, 255),
            "ear_inner": (255, 190, 210, 255),
            "belly": (255, 255, 255, 200),
            "blush": (255, 170, 190, 100),
            "eye": (52, 66, 82, 255),
            "sweat": (130, 185, 235, 200),
        },
        "choco": {  # 可可：焦糖棕
            "name": "可可",
            "body_top": (214, 171, 132, 255),
            "body_bottom": (174, 124, 88, 255),
            "outline": (94, 60, 36, 255),
            "ear_inner": (255, 205, 158, 255),
            "belly": (255, 238, 220, 180),
            "blush": (240, 130, 110, 100),
            "eye": (48, 30, 18, 255),
            "sweat": (150, 205, 255, 200),
        },
        "midnight": {   # 子夜：黑猫 + 琥珀眼
            "name": "子夜",
            "body_top": (64, 70, 92, 255),
            "body_bottom": (44, 48, 66, 255),
            "outline": (20, 24, 36, 255),
            "ear_inner": (255, 196, 110, 255),
            "belly": (120, 128, 150, 140),
            "blush": (255, 140, 130, 80),
            "eye": (255, 205, 100, 255),
            "sweat": (140, 195, 255, 230),
        },
    }



    # ── 皮肤中文名（桌宠右键"换皮肤"）───────────────────────
    SKIN_NAMES = {
        "milk": "奶糖",
        "snow": "雪团",
        "choco": "可可",
        "midnight": "子夜",
    }


    @classmethod
    def save_pet_skin(cls, key: str) -> None:
        from app.config import _settings   # 延迟：模块级会成环
        from app.config import _settings   # 延迟
        _settings().setValue(cls.KEY_PET_SKIN, key)


    @classmethod
    def get_pet_skin(cls) -> str:
        from app.config import _settings   # 延迟：模块级会成环
        """上次选择的桌宠皮肤 key（非法/缺失回退默认"milk"）"""
        key = str(_settings().value(cls.KEY_PET_SKIN, "milk"))
        return key if key in cls.PET_SKINS else "milk"


    @classmethod
    def save_ui_skin(cls, key: str) -> None:
        from app.config import _settings   # 延迟：模块级会成环
        if key not in cls.UI_SKINS:
            return
        from app.config import _settings   # 延迟
        _settings().setValue(cls.KEY_UI_SKIN, key)


    @classmethod
    def get_ui_skin(cls) -> str:
        from app.config import _settings   # 延迟：模块级会成环
        """当前视觉皮肤 key；缺省/非法回退默认皮肤

        与 get_ui_scale 同一白名单范式：偏好被手改或旧版本遗留未知值时，
        退回默认皮肤而不是让界面落到一个选不出来的状态。
        """
        val = str(_settings().value(cls.KEY_UI_SKIN, cls.UI_SKIN_DEFAULT) or "")
        return val if val in cls.UI_SKINS else cls.UI_SKIN_DEFAULT
