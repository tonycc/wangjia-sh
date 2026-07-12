# 家具俯视图标 v2:精致彩平风(暖木+深织物,渐变与细节分层)。
# 约定:正面朝下(+y),渲染按 orientation 旋转;viewBox 按家具典型宽深比。
import os

OUT = os.path.join(os.path.dirname(__file__), "..", "miniprogram", "assets", "furniture-icons")

# 色板
WOOD_L = "#c9a06d"   # 浅木
WOOD_M = "#a87f4f"   # 中木
WOOD_D = "#7d5a35"   # 深木
WOOD_LINE = "#6b4c2c"
FABRIC_D = "#3e4a56"  # 深织物(被子/沙发)
FABRIC_M = "#5c6a78"
FABRIC_L = "#8494a2"
WHITE = "#f6f4ef"    # 白织物/瓷
CREAM = "#ece7dd"
METAL = "#b9bfc4"
DARK = "#2e3338"
ACCENT = "#c96f4a"   # 点缀暖橙
STONE = "#dfe3e5"    # 瓷砖/石面
INK = "#3a3f44"


def svg(vw, vh, body, defs=""):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw} {vh}">'
        + (f"<defs>{defs}</defs>" if defs else "")
        + body
        + "</svg>"
    )


def grad(gid, c1, c2, x1=0, y1=0, x2=0, y2=1):
    return (
        f'<linearGradient id="{gid}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">'
        f'<stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>'
    )


ICONS = {}

# ---- 床(180×200):床头板+双枕+白床单+深色被子(翻折高光)+床尾毯 ----
ICONS["bed.svg"] = svg(180, 200, (
    f'<rect x="4" y="2" width="172" height="26" rx="6" fill="url(#hb)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<rect x="8" y="22" width="164" height="174" rx="10" fill="{WHITE}" stroke="#c9c2b5" stroke-width="1.5"/>'
    # 枕头
    f'<rect x="18" y="32" width="66" height="32" rx="12" fill="#ffffff" stroke="#d5cfc2" stroke-width="1.5"/>'
    f'<rect x="96" y="32" width="66" height="32" rx="12" fill="#ffffff" stroke="#d5cfc2" stroke-width="1.5"/>'
    f'<path d="M28 48 h46 M106 48 h46" stroke="#e3ddd0" stroke-width="3" stroke-linecap="round"/>'
    # 被子(翻折)
    f'<rect x="8" y="86" width="164" height="110" rx="10" fill="url(#qt)"/>'
    f'<rect x="8" y="86" width="164" height="18" fill="{FABRIC_L}" opacity="0.9"/>'
    f'<path d="M8 104 h164" stroke="#2f3945" stroke-width="1.5" opacity="0.6"/>'
    f'<path d="M30 120 q60 10 120 0 M30 150 q60 10 120 0" stroke="#333d49" stroke-width="2" fill="none" opacity="0.5"/>'
    # 床尾毯
    f'<rect x="8" y="168" width="164" height="22" fill="{ACCENT}" opacity="0.92"/>'
    f'<path d="M8 173 h164 M8 184 h164" stroke="#a4552f" stroke-width="1.5" opacity="0.7"/>'
), grad("hb", WOOD_M, WOOD_D) + grad("qt", "#485664", FABRIC_D))

# ---- 儿童床(160×180):同构,暖橙被子 ----
ICONS["kids-bed.svg"] = svg(160, 180, (
    f'<rect x="4" y="2" width="152" height="22" rx="6" fill="url(#khb)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<rect x="8" y="20" width="144" height="156" rx="10" fill="{WHITE}" stroke="#c9c2b5" stroke-width="1.5"/>'
    f'<rect x="20" y="30" width="120" height="28" rx="11" fill="#ffffff" stroke="#d5cfc2" stroke-width="1.5"/>'
    f'<rect x="8" y="74" width="144" height="102" rx="10" fill="url(#kqt)"/>'
    f'<rect x="8" y="74" width="144" height="16" fill="#f0b98c" opacity="0.95"/>'
    f'<circle cx="50" cy="118" r="9" fill="#fff" opacity="0.55"/>'
    f'<circle cx="96" cy="146" r="7" fill="#fff" opacity="0.45"/>'
    f'<circle cx="120" cy="106" r="6" fill="#fff" opacity="0.5"/>'
), grad("khb", WOOD_M, WOOD_D) + grad("kqt", "#e08a52", ACCENT))

# ---- 床头柜(80×80):木面+台灯 ----
ICONS["nightstand.svg"] = svg(80, 80, (
    f'<rect x="4" y="4" width="72" height="72" rx="10" fill="url(#nw)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<rect x="10" y="10" width="60" height="60" rx="7" fill="{WOOD_L}" opacity="0.5"/>'
    f'<circle cx="40" cy="40" r="17" fill="{CREAM}" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<circle cx="40" cy="40" r="8" fill="{WHITE}"/>'
    f'<circle cx="40" cy="40" r="3" fill="{WOOD_D}"/>'
), grad("nw", WOOD_L, WOOD_M))

# ---- 衣柜(200×60):深木+门缝+把手 ----
ICONS["wardrobe.svg"] = svg(200, 60, (
    f'<rect x="3" y="3" width="194" height="54" rx="7" fill="url(#ww)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M52 6 v48 M100 6 v48 M148 6 v48" stroke="{WOOD_LINE}" stroke-width="1.5" opacity="0.75"/>'
    f'<rect x="8" y="8" width="184" height="8" rx="4" fill="#ffffff" opacity="0.18"/>'
    f'<circle cx="45" cy="30" r="2.6" fill="{DARK}"/><circle cx="59" cy="30" r="2.6" fill="{DARK}"/>'
    f'<circle cx="93" cy="30" r="2.6" fill="{DARK}"/><circle cx="107" cy="30" r="2.6" fill="{DARK}"/>'
    f'<circle cx="141" cy="30" r="2.6" fill="{DARK}"/><circle cx="155" cy="30" r="2.6" fill="{DARK}"/>'
), grad("ww", WOOD_M, WOOD_D))

# ---- 沙发(220×90):深灰织物+分块坐垫+靠枕 ----
ICONS["sofa.svg"] = svg(220, 90, (
    f'<rect x="2" y="2" width="216" height="86" rx="14" fill="url(#sb)" stroke="#333d47" stroke-width="1.5"/>'
    f'<rect x="14" y="6" width="192" height="20" rx="8" fill="{FABRIC_M}"/>'
    # 靠枕
    f'<rect x="30" y="8" width="34" height="18" rx="7" fill="{ACCENT}" transform="rotate(-4 47 17)"/>'
    f'<rect x="158" y="8" width="34" height="18" rx="7" fill="{CREAM}" transform="rotate(4 175 17)"/>'
    # 坐垫三块
    f'<rect x="16" y="30" width="60" height="52" rx="8" fill="url(#sc)"/>'
    f'<rect x="80" y="30" width="60" height="52" rx="8" fill="url(#sc)"/>'
    f'<rect x="144" y="30" width="60" height="52" rx="8" fill="url(#sc)"/>'
    f'<path d="M16 56 h188" stroke="#39434e" stroke-width="1.2" opacity="0.5"/>'
    # 扶手
    f'<rect x="2" y="2" width="14" height="86" rx="7" fill="{FABRIC_M}"/>'
    f'<rect x="204" y="2" width="14" height="86" rx="7" fill="{FABRIC_M}"/>'
), grad("sb", "#4c5865", FABRIC_D) + grad("sc", "#6a7886", FABRIC_M))

# ---- 茶几(120×70):木纹+托盘与书 ----
ICONS["coffee-table.svg"] = svg(120, 70, (
    f'<rect x="3" y="3" width="114" height="64" rx="10" fill="url(#ct)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M10 18 h100 M10 34 h100 M10 50 h100" stroke="{WOOD_LINE}" stroke-width="1" opacity="0.25"/>'
    f'<circle cx="44" cy="35" r="15" fill="{CREAM}" stroke="{WOOD_LINE}" stroke-width="1.2"/>'
    f'<circle cx="44" cy="35" r="6" fill="{ACCENT}"/>'
    f'<rect x="72" y="22" width="30" height="20" rx="3" fill="{INK}" transform="rotate(6 87 32)"/>'
    f'<rect x="74" y="26" width="26" height="3" fill="#ffffff" opacity="0.5" transform="rotate(6 87 32)"/>'
), grad("ct", WOOD_L, WOOD_M))

# ---- 电视柜(200×50):木柜+电视黑条 ----
ICONS["tv-cabinet.svg"] = svg(200, 50, (
    f'<rect x="3" y="12" width="194" height="35" rx="6" fill="url(#tc)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M66 14 v31 M134 14 v31" stroke="{WOOD_LINE}" stroke-width="1.2" opacity="0.6"/>'
    f'<rect x="40" y="2" width="120" height="12" rx="3" fill="{DARK}"/>'
    f'<rect x="44" y="5" width="112" height="6" rx="2" fill="#4b5560"/>'
    f'<circle cx="26" cy="30" r="6" fill="{CREAM}" stroke="{WOOD_LINE}" stroke-width="1"/>'
    f'<rect x="168" y="22" width="18" height="16" rx="2" fill="{INK}" opacity="0.8"/>'
), grad("tc", WOOD_L, WOOD_M))

# ---- 餐桌(160×90):木面+餐位 ----
ICONS["dining-table.svg"] = svg(160, 90, (
    f'<rect x="3" y="3" width="154" height="84" rx="10" fill="url(#dt)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M12 24 h136 M12 45 h136 M12 66 h136" stroke="{WOOD_LINE}" stroke-width="1" opacity="0.2"/>'
    f'<circle cx="45" cy="45" r="16" fill="{WHITE}" stroke="#cfc8bb" stroke-width="1.5"/>'
    f'<circle cx="45" cy="45" r="10" fill="{CREAM}"/>'
    f'<circle cx="115" cy="45" r="16" fill="{WHITE}" stroke="#cfc8bb" stroke-width="1.5"/>'
    f'<circle cx="115" cy="45" r="10" fill="{CREAM}"/>'
    f'<rect x="72" y="34" width="16" height="22" rx="4" fill="{ACCENT}"/>'
    f'<circle cx="80" cy="41" r="3.5" fill="#8a4325"/>'
), grad("dt", WOOD_L, WOOD_M))

# ---- 餐椅(50×50):软垫+靠背 ----
ICONS["dining-chair.svg"] = svg(50, 50, (
    f'<rect x="5" y="2" width="40" height="12" rx="6" fill="{WOOD_M}" stroke="{WOOD_LINE}" stroke-width="1.2"/>'
    f'<rect x="6" y="10" width="38" height="36" rx="9" fill="url(#dc)" stroke="{WOOD_LINE}" stroke-width="1.2"/>'
    f'<rect x="12" y="16" width="26" height="24" rx="6" fill="{CREAM}" opacity="0.65"/>'
), grad("dc", WOOD_L, WOOD_M))

# ---- 座椅(55×55) ----
ICONS["chair.svg"] = svg(55, 55, (
    f'<rect x="6" y="2" width="43" height="13" rx="6" fill="{FABRIC_M}" stroke="#3c4650" stroke-width="1.2"/>'
    f'<rect x="7" y="11" width="41" height="40" rx="10" fill="url(#ch)" stroke="#3c4650" stroke-width="1.2"/>'
    f'<rect x="14" y="18" width="27" height="26" rx="7" fill="{FABRIC_L}" opacity="0.55"/>'
), grad("ch", FABRIC_L, FABRIC_M))

# ---- 休闲椅(70×70):圆润单椅+搭毯 ----
ICONS["lounge-chair.svg"] = svg(70, 70, (
    f'<circle cx="35" cy="37" r="30" fill="url(#lc)" stroke="#3c4650" stroke-width="1.5"/>'
    f'<path d="M9 30 a30 30 0 0 1 52 0" fill="{FABRIC_M}"/>'
    f'<circle cx="35" cy="42" r="18" fill="{FABRIC_L}" opacity="0.7"/>'
    f'<rect x="44" y="12" width="16" height="30" rx="5" fill="{ACCENT}" transform="rotate(18 52 27)" opacity="0.95"/>'
), grad("lc", FABRIC_L, FABRIC_M))

# ---- 书桌(140×70):木面+笔记本+杯 ----
ICONS["desk.svg"] = svg(140, 70, (
    f'<rect x="3" y="3" width="134" height="64" rx="8" fill="url(#dk)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<rect x="34" y="16" width="44" height="32" rx="3" fill="{STONE}" stroke="#b7bcbf" stroke-width="1.2" transform="rotate(-3 56 32)"/>'
    f'<rect x="38" y="20" width="36" height="20" rx="2" fill="{INK}" transform="rotate(-3 56 32)"/>'
    f'<circle cx="102" cy="26" r="7" fill="{WHITE}" stroke="#cfc8bb" stroke-width="1.2"/>'
    f'<rect x="92" y="42" width="26" height="6" rx="3" fill="{WOOD_D}" opacity="0.8"/>'
), grad("dk", WOOD_L, WOOD_M))

# ---- 书架(160×45):深木+书列 ----
books = "".join(
    f'<rect x="{x}" y="8" width="{w}" height="29" rx="1.5" fill="{c}"/>'
    for x, w, c in [
        (12, 7, "#7a4a35"), (21, 6, CREAM), (29, 8, "#4a6478"), (39, 6, ACCENT),
        (47, 7, "#8a8f6a"), (58, 8, "#3e4a56"), (68, 6, CREAM), (76, 7, "#a4552f"),
        (86, 6, "#5c6a78"), (94, 8, "#7a4a35"), (104, 6, CREAM), (112, 7, "#4a6478"),
        (122, 8, ACCENT), (132, 6, "#8a8f6a"), (140, 8, "#3e4a56"),
    ]
)
ICONS["bookshelf.svg"] = svg(160, 45, (
    f'<rect x="3" y="3" width="154" height="39" rx="5" fill="url(#bs)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    + books
), grad("bs", WOOD_M, WOOD_D))

# ---- 橱柜(200×60):石面台+分格 ----
ICONS["kitchen-cabinet.svg"] = svg(200, 60, (
    f'<rect x="3" y="3" width="194" height="54" rx="6" fill="url(#kc)" stroke="#b0b5b8" stroke-width="1.5"/>'
    f'<path d="M52 5 v50 M100 5 v50 M148 5 v50" stroke="#b0b5b8" stroke-width="1.2" opacity="0.7"/>'
    f'<rect x="8" y="8" width="184" height="7" rx="3.5" fill="#ffffff" opacity="0.55"/>'
    f'<rect x="110" y="20" width="30" height="22" rx="4" fill="{WOOD_L}" opacity="0.75"/>'
    f'<circle cx="170" cy="31" r="8" fill="{CREAM}" stroke="#b0b5b8" stroke-width="1"/>'
), grad("kc", "#eceff0", STONE))

# ---- 灶台(90×60):黑面双灶 ----
ICONS["stove.svg"] = svg(90, 60, (
    f'<rect x="3" y="3" width="84" height="54" rx="6" fill="url(#st)" stroke="#1f2428" stroke-width="1.5"/>'
    f'<circle cx="28" cy="30" r="16" fill="none" stroke="#565e66" stroke-width="3"/>'
    f'<circle cx="28" cy="30" r="8" fill="none" stroke="#565e66" stroke-width="2.5"/>'
    f'<circle cx="28" cy="30" r="2.5" fill="#6d767e"/>'
    f'<circle cx="63" cy="30" r="16" fill="none" stroke="#565e66" stroke-width="3"/>'
    f'<circle cx="63" cy="30" r="8" fill="none" stroke="#565e66" stroke-width="2.5"/>'
    f'<circle cx="63" cy="30" r="2.5" fill="#6d767e"/>'
), grad("st", "#3a4147", DARK))

# ---- 水槽(80×60):不锈钢 ----
ICONS["sink.svg"] = svg(80, 60, (
    f'<rect x="3" y="3" width="74" height="54" rx="6" fill="url(#sk)" stroke="#9aa0a5" stroke-width="1.5"/>'
    f'<rect x="10" y="12" width="60" height="38" rx="7" fill="#cfd4d8" stroke="#9aa0a5" stroke-width="1.2"/>'
    f'<rect x="16" y="18" width="48" height="26" rx="5" fill="#aeb5ba"/>'
    f'<circle cx="40" cy="31" r="3" fill="#7f868c"/>'
    f'<circle cx="40" cy="8" r="3.5" fill="#7f868c"/>'
), grad("sk", "#e4e8ea", METAL))

# ---- 马桶(60×80) ----
ICONS["toilet.svg"] = svg(60, 80, (
    f'<rect x="6" y="2" width="48" height="20" rx="6" fill="url(#tl)" stroke="#c3c8ca" stroke-width="1.5"/>'
    f'<circle cx="30" cy="12" r="3" fill="{METAL}"/>'
    f'<ellipse cx="30" cy="49" rx="23" ry="28" fill="{WHITE}" stroke="#c3c8ca" stroke-width="1.5"/>'
    f'<ellipse cx="30" cy="49" rx="15" ry="19" fill="{STONE}"/>'
    f'<ellipse cx="30" cy="49" rx="9" ry="12" fill="#c8cdd0"/>'
), grad("tl", "#ffffff", STONE))

# ---- 洗手台(70×55) ----
ICONS["washbasin.svg"] = svg(70, 55, (
    f'<rect x="3" y="3" width="64" height="49" rx="7" fill="url(#wb)" stroke="#b0b5b8" stroke-width="1.5"/>'
    f'<ellipse cx="35" cy="30" rx="21" ry="15" fill="{WHITE}" stroke="#c3c8ca" stroke-width="1.2"/>'
    f'<ellipse cx="35" cy="30" rx="13" ry="8.5" fill="{STONE}"/>'
    f'<circle cx="35" cy="12" r="3.5" fill="{METAL}"/>'
    f'<rect x="33.5" y="12" width="3" height="8" fill="{METAL}"/>'
), grad("wb", "#eceff0", STONE))

# ---- 淋浴(90×90):底盘+花洒 ----
ICONS["shower.svg"] = svg(90, 90, (
    f'<rect x="3" y="3" width="84" height="84" rx="10" fill="url(#sh)" stroke="#b0b5b8" stroke-width="1.5"/>'
    f'<rect x="10" y="10" width="70" height="70" rx="7" fill="none" stroke="#c3c8ca" stroke-width="1.2" stroke-dasharray="5 4"/>'
    f'<circle cx="45" cy="45" r="16" fill="{METAL}" stroke="#9aa0a5" stroke-width="1.2"/>'
    + "".join(
        f'<circle cx="{45 + dx}" cy="{45 + dy}" r="1.6" fill="#7f868c"/>'
        for dx, dy in [(0, 0), (-7, 0), (7, 0), (0, -7), (0, 7), (-5, -5), (5, 5), (-5, 5), (5, -5)]
    )
    + f'<circle cx="45" cy="82" r="4" fill="#9aa0a5"/>'
), grad("sh", "#eef1f2", STONE))

# ---- 洗衣机(65×65) ----
ICONS["washing-machine.svg"] = svg(65, 65, (
    f'<rect x="3" y="3" width="59" height="59" rx="8" fill="url(#wm)" stroke="#c3c8ca" stroke-width="1.5"/>'
    f'<circle cx="32.5" cy="34" r="19" fill="{STONE}" stroke="#b0b5b8" stroke-width="1.5"/>'
    f'<circle cx="32.5" cy="34" r="12" fill="#9fb4c4"/>'
    f'<circle cx="32.5" cy="34" r="12" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.5"/>'
    f'<rect x="8" y="7" width="26" height="6" rx="3" fill="#c3c8ca"/>'
    f'<circle cx="53" cy="10" r="3" fill="{ACCENT}"/>'
), grad("wm", "#ffffff", "#e7eaec"))

# ---- 鞋柜(120×40) ----
ICONS["shoe-cabinet.svg"] = svg(120, 40, (
    f'<rect x="3" y="3" width="114" height="34" rx="5" fill="url(#sc2)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M42 5 v30 M79 5 v30" stroke="{WOOD_LINE}" stroke-width="1.2" opacity="0.6"/>'
    f'<rect x="8" y="8" width="104" height="5" rx="2.5" fill="#ffffff" opacity="0.2"/>'
    f'<circle cx="35" cy="20" r="2.2" fill="{DARK}"/><circle cx="72" cy="20" r="2.2" fill="{DARK}"/><circle cx="109" cy="20" r="2.2" fill="{DARK}"/>'
), grad("sc2", WOOD_M, WOOD_D))

# ---- 挂衣架(50×50) ----
ICONS["coat-rack.svg"] = svg(50, 50, (
    f'<circle cx="25" cy="25" r="21" fill="none" stroke="{WOOD_M}" stroke-width="2.5"/>'
    + "".join(
        f'<line x1="25" y1="25" x2="{25 + dx}" y2="{25 + dy}" stroke="{WOOD_D}" stroke-width="2.5" stroke-linecap="round"/>'
        for dx, dy in [(0, -19), (16, -10), (16, 10), (0, 19), (-16, 10), (-16, -10)]
    )
    + f'<circle cx="25" cy="25" r="5" fill="{WOOD_D}"/>'
    + "".join(
        f'<circle cx="{25 + dx}" cy="{25 + dy}" r="3" fill="{ACCENT}"/>'
        for dx, dy in [(0, -19), (16, -10), (16, 10), (0, 19), (-16, 10), (-16, -10)]
    )
))

# ---- 储物柜(100×45) ----
ICONS["storage-cabinet.svg"] = svg(100, 45, (
    f'<rect x="3" y="3" width="94" height="39" rx="5" fill="url(#stc)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M50 5 v35" stroke="{WOOD_LINE}" stroke-width="1.2" opacity="0.7"/>'
    f'<rect x="8" y="8" width="84" height="5" rx="2.5" fill="#ffffff" opacity="0.2"/>'
    f'<circle cx="43" cy="23" r="2.4" fill="{DARK}"/><circle cx="57" cy="23" r="2.4" fill="{DARK}"/>'
), grad("stc", WOOD_M, WOOD_D))

# ---- 餐边柜(160×45) ----
ICONS["sideboard.svg"] = svg(160, 45, (
    f'<rect x="3" y="3" width="154" height="39" rx="5" fill="url(#sbd)" stroke="{WOOD_LINE}" stroke-width="1.5"/>'
    f'<path d="M56 5 v35 M104 5 v35" stroke="{WOOD_LINE}" stroke-width="1.2" opacity="0.65"/>'
    f'<rect x="8" y="8" width="144" height="5" rx="2.5" fill="#ffffff" opacity="0.2"/>'
    f'<circle cx="30" cy="14" r="6" fill="{CREAM}" stroke="{WOOD_LINE}" stroke-width="1"/>'
    f'<rect x="120" y="10" width="22" height="10" rx="2" fill="{ACCENT}" opacity="0.9"/>'
    f'<circle cx="49" cy="23" r="2.2" fill="{DARK}"/><circle cx="63" cy="23" r="2.2" fill="{DARK}"/>'
    f'<circle cx="97" cy="23" r="2.2" fill="{DARK}"/><circle cx="111" cy="23" r="2.2" fill="{DARK}"/>'
), grad("sbd", WOOD_M, WOOD_D))

os.makedirs(OUT, exist_ok=True)
for name, content in ICONS.items():
    with open(os.path.join(OUT, name), "w") as f:
        f.write(content + "\n")
print(f"generated {len(ICONS)} icons")
missing = set(os.listdir(OUT)) - set(ICONS)
print("untouched(kept):", sorted(missing))
