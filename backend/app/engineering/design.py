"""Versioned design references. Only validated colours and local constants become CSS."""

import json
from typing import Literal

from pydantic import BaseModel, Field

from ..runtime import BuildError

SHEET = "frontend/src/atoms-theme.css"
ENTRY = "frontend/src/main.tsx"
IMPORT = "import './atoms-theme.css'"
SANS = 'system-ui, "Microsoft YaHei", sans-serif'
SERIF = 'Georgia, "Songti SC", "SimSun", serif'
# canvas, ink, accent, display face, space unit, radius, composition
STYLES = {
    "editorial": (
        "#f8f6f1",
        "#20221f",
        "#973d24",
        SERIF,
        10,
        2,
        "大标题配导语，主次分栏，用细线和留白区分段落。手机先展示主内容。",
    ),
    "organic": (
        "#faf4e8",
        "#392f28",
        "#825632",
        SERIF,
        10,
        14,
        "以自然材质和不对称留白突出主体。手机按阅读顺序单列排列。",
    ),
    "gallery": (
        "#16171b",
        "#f7f6f1",
        "#f5ca80",
        SANS,
        12,
        4,
        "大幅作品与紧凑图注交错，保留原始比例。窄屏先展示当前作品和操作。",
    ),
    "workspace": (
        "#f4f6fa",
        "#182639",
        "#2858ad",
        SANS,
        6,
        6,
        "紧凑工具栏、明确筛选和对齐的行列。窄屏折叠次要信息，保留主要操作与状态。",
    ),
    "playful": (
        "#fff9e9",
        "#23213a",
        "#6b39b3",
        SANS,
        8,
        20,
        "用对比色块、圆润轮廓与少量插画组织内容，手机突出单个主要动作。",
    ),
    "minimal": (
        "#ffffff",
        "#192224",
        "#146350",
        SANS,
        8,
        8,
        "限制正文行宽，用字号和间距组织层级。手机保证留白和可点按区域。",
    ),
}


class Brief(BaseModel):
    style: Literal["editorial", "organic", "gallery", "workspace", "playful", "minimal"]
    layout: str = Field(min_length=1, max_length=200)
    # Only explicit palette requests override a reference.
    background: str | None = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    foreground: str | None = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    accent: str | None = Field(pattern=r"^#[0-9a-fA-F]{6}$")


def reference(files):
    return json.loads(files["project.json"]).get("design")


def _lightness(color):
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def readable_on(color):
    return "#000000" if _lightness(color) > 0.179 else "#ffffff"


def install(files, brief, direction, new):
    """Existing projects are left byte-for-byte untouched unless globally restyled."""
    if not new and not brief:
        return reference(files)
    if not brief:
        brief = Brief(
            style="workspace" if direction.get("delivery") == "persistent" else "minimal",
            layout="先呈现核心内容，再提供主要操作，窄屏按优先级重排。",
            background=None,
            foreground=None,
            accent=direction.get("accent"),
        ).model_dump()
    else:
        brief = Brief.model_validate(brief).model_dump()
    name = brief["style"]
    bg, ink, accent, face, space, radius, guide = STYLES[name]
    bg = brief.get("background") or bg
    ink = brief.get("foreground") or (readable_on(bg) if brief.get("background") else ink)
    accent = brief.get("accent") or accent
    tokens = {
        "paper": bg,
        "ink": ink,
        "accent": accent,
        "on-accent": readable_on(accent),
        "display": face,
        "space": f"{space}px",
        "radius": f"{radius}px",
    }
    design = {"style": name, "layout": brief["layout"], "reference": guide, "tokens": tokens}
    meta = json.loads(files["project.json"])
    if SHEET in files and not meta.get("design"):
        raise BuildError("设计样式文件名与已有文件冲突，保留原工程。")
    files["project.json"] = json.dumps({**meta, "design": design}, ensure_ascii=False, indent=2)
    files[SHEET] = (
        ":root {\n" + "".join(f"  --atoms-{k}: {v};\n" for k, v in tokens.items()) + "}\n"
        ":where(body) { background: var(--atoms-paper); color: var(--atoms-ink); }\n"
        ":where(h1,h2,h3) { font-family: var(--atoms-display); }\n"
        ":where(button,input,select,textarea) { font: inherit; }\n"
        ":where(:focus-visible) { outline: 2px solid var(--atoms-accent); outline-offset: 3px; }\n"
    )
    if IMPORT not in files[ENTRY]:
        files[ENTRY] = IMPORT + "\n" + files[ENTRY]
    return design
