# 家具俯视贴图素材生成(一次性离线工程 MVP:24 类 × 1 张)。
# 【已归档】本工具曾用 LiblibAI star-3-ultra 纯文生图产素材,产物已上传 COS
# (assets/furniture-photos/v2,小程序 furniture-icons.ts 引用)。阶段 D 起 Liblib
# 协议已删除,本脚本不再可运行,仅作素材来源的考古记录保留。
# 用法(历史):cd apps/api && uv run python scripts/gen_furniture_photos.py
# 产物在 scripts/runs/furniture-photos/(git-ignore);挑选合格项上传 COS
# assets/furniture-photos/v1/(对象级 public-read ACL),前端映射见
# miniprogram/lib/floorplan/furniture-icons.ts 的 FURNITURE_PHOTOS
from __future__ import annotations

import sys as _sys

if __name__ == "__main__":
    _sys.stderr.write(
        "gen_furniture_photos.py 已随阶段 D 归档:Liblib 协议已删除,本工具不再可执行。\n"
        "素材产物在 COS assets/furniture-photos/v2(小程序 furniture-icons.ts 引用)。\n"
    )
    _sys.exit(1)

import argparse
import base64
import hashlib
import hmac
import sys
import time
import uuid
from collections import deque
from pathlib import Path

import httpx
from PIL import Image
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # apps/api 根,复用 app.core 解密

OUT_RAW = Path(__file__).parent / "runs" / "furniture-photos" / "raw"
OUT_CUT = Path(__file__).parent / "runs" / "furniture-photos" / "cutout"
DB_URL = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
ULTRA_PATH = "/api/generate/webui/text2img/ultra"
STATUS_PATH = "/api/generate/webui/status"

STYLE = (
    "top-down orthographic view, viewed directly from above at 90 degrees, "
    "flat lay product photography, pure white background, single piece of furniture "
    "centered and fully visible, modern minimalist style, warm wood and soft fabric, "
    "soft even studio lighting, photorealistic, no perspective, no shadows on background"
)

PROMPTS: dict[str, str] = {
    "床": (
        "a modern double bed with wooden headboard, white pillows and dark blue "
        f"duvet with throw blanket, {STYLE}"
    ),
    "床头柜": f"a small wooden bedside nightstand with a table lamp on top, {STYLE}",
    "衣柜": f"a wooden wardrobe closet cabinet, rectangular top view, {STYLE}",
    "儿童床": f"a kids single bed with colorful orange duvet and pillow, {STYLE}",
    "沙发": f"a three-seat gray fabric sofa with cushions and two accent pillows, {STYLE}",
    "茶几": f"a wooden coffee table with a tray and a book on top, {STYLE}",
    "电视柜": f"a low wooden TV console cabinet with a flat TV lying on it, {STYLE}",
    "书桌": f"a wooden desk with laptop and coffee cup, {STYLE}",
    "书架": f"an open bookshelf filled with colorful books, {STYLE}",
    "座椅": f"a fabric armchair, {STYLE}",
    "休闲椅": f"a round lounge chair with an orange throw blanket, {STYLE}",
    "餐桌": f"a wooden dining table set with two plates and a small centerpiece, {STYLE}",
    "餐椅": f"a wooden dining chair with cushion, {STYLE}",
    "餐边柜": f"a wooden sideboard buffet cabinet with decor items on top, {STYLE}",
    "橱柜": f"a kitchen counter cabinet with light stone countertop, {STYLE}",
    "灶台": f"a black gas cooktop stove with two burners, {STYLE}",
    "水槽": f"a stainless steel kitchen sink with faucet, {STYLE}",
    "马桶": f"a white ceramic toilet, {STYLE}",
    "洗手台": f"a bathroom vanity washbasin counter with round ceramic sink and faucet, {STYLE}",
    "淋浴": f"a square shower base tray with chrome rain shower head, {STYLE}",
    "洗衣机": f"a white front-load washing machine, {STYLE}",
    "鞋柜": f"a slim wooden shoe cabinet, {STYLE}",
    "挂衣架": f"a standing coat rack with radial hooks, {STYLE}",
    "储物柜": f"a wooden storage cabinet with two doors, {STYLE}",
}

NAME_EN = {
    "床": "bed", "床头柜": "nightstand", "衣柜": "wardrobe", "儿童床": "kids-bed",
    "沙发": "sofa", "茶几": "coffee-table", "电视柜": "tv-cabinet", "书桌": "desk",
    "书架": "bookshelf", "座椅": "chair", "休闲椅": "lounge-chair", "餐桌": "dining-table",
    "餐椅": "dining-chair", "餐边柜": "sideboard", "橱柜": "kitchen-cabinet", "灶台": "stove",
    "水槽": "sink", "马桶": "toilet", "洗手台": "washbasin", "淋浴": "shower",
    "洗衣机": "washing-machine", "鞋柜": "shoe-cabinet", "挂衣架": "coat-rack",
    "储物柜": "storage-cabinet",
}


def load_credentials() -> tuple[str, str, str]:
    from app.core.secret_crypto import decrypt

    engine = create_engine(DB_URL)
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT api_key_ciphertext, endpoint FROM ai_model_configs "
            "WHERE protocol='liblib_ultra' AND deleted_at IS NULL LIMIT 1"
        )).fetchone()
    if not row:
        raise SystemExit("未找到 LiblibAI 配置")
    api_key = decrypt(row[0])
    access_key, _, secret_key = api_key.partition(":")
    endpoint = (row[1] or "https://openapi.liblibai.cloud").rstrip("/")
    return access_key.strip(), secret_key.strip(), endpoint


def signed_url(base: str, uri: str, access_key: str, secret_key: str) -> str:
    timestamp = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    content = "&".join((uri, timestamp, nonce))
    digest = hmac.new(secret_key.encode(), content.encode(), hashlib.sha1).digest()
    signature = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return (
        f"{base}{uri}?AccessKey={access_key}&Signature={signature}"
        f"&Timestamp={timestamp}&SignatureNonce={nonce}"
    )


def generate_one(client: httpx.Client, creds: tuple[str, str, str], prompt: str) -> bytes:
    access_key, secret_key, base = creds
    payload = {
        "templateUuid": "5d7e67009b344550bc1aa6ccbfa1d7f4",
        "generateParams": {
            "prompt": prompt,
            "imageSize": {"width": 1024, "height": 1024},
            "imgCount": 1,
        },
    }
    for attempt in range(4):
        resp = client.post(signed_url(base, ULTRA_PATH, access_key, secret_key), json=payload)
        data = resp.json()
        if data.get("code") == 0:
            generate_uuid = data["data"]["generateUuid"]
            break
        if "429" in str(resp.status_code) or data.get("code") == 429:
            time.sleep(min(10 * 2**attempt, 30))
            continue
        raise RuntimeError(f"提交失败: http={resp.status_code} body={data}")
    else:
        raise RuntimeError("提交重试耗尽")

    deadline = time.monotonic() + 180
    while True:
        resp = client.post(
            signed_url(base, STATUS_PATH, access_key, secret_key),
            json={"generateUuid": generate_uuid},
        )
        data = resp.json().get("data") or {}
        status = data.get("generateStatus") or 0
        if status == 5:
            image_url = data["images"][0]["imageUrl"]
            image = client.get(image_url)
            image.raise_for_status()
            return image.content
        if status in (6, 7):
            raise RuntimeError(f"生成失败: {data.get('generateMsg')}")
        if time.monotonic() > deadline:
            raise RuntimeError("轮询超时")
        time.sleep(2.5)


def cutout_white_background(src: Path, dst: Path) -> None:
    """抠图:优先 rembg(U2Net 物体分割,连软阴影一起干净移除);
    未安装时回退边界泛洪(会残留软阴影,仅应急)。
    rembg 依赖需老解释器:uv run --python 3.11 --with "rembg[cpu]" --with pillow ...
    """
    try:
        from rembg import remove  # type: ignore

        img = remove(Image.open(src))
        bbox = img.getbbox()
        if bbox:
            pad = 8
            w, h = img.size
            bbox = (
                max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                min(w, bbox[2] + pad), min(h, bbox[3] + pad),
            )
            img = img.crop(bbox)
        img.thumbnail((512, 512), Image.LANCZOS)
        img.save(dst, "PNG", optimize=True)
        return
    except ImportError:
        pass
    _cutout_flood_fill(src, dst)


def _cutout_flood_fill(src: Path, dst: Path) -> None:
    """边界泛洪抠白底(兜底):只抠与图片边界连通的近白区域。"""
    img = Image.open(src).convert("RGBA")
    w, h = img.size
    px = img.load()

    def is_whitish(x: int, y: int) -> bool:
        r, g, b, _ = px[x, y]
        return r > 232 and g > 232 and b > 232 and max(r, g, b) - min(r, g, b) < 14

    seen = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_whitish(x, y) and not seen[y * w + x]:
                seen[y * w + x] = 1
                queue.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if is_whitish(x, y) and not seen[y * w + x]:
                seen[y * w + x] = 1
                queue.append((x, y))
    while queue:
        x, y = queue.popleft()
        px[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and is_whitish(nx, ny):
                seen[ny * w + nx] = 1
                queue.append((nx, ny))

    bbox = img.getbbox()
    if bbox:
        pad = 8
        bbox = (
            max(0, bbox[0] - pad), max(0, bbox[1] - pad),
            min(w, bbox[2] + pad), min(h, bbox[3] + pad),
        )
        img = img.crop(bbox)
    img.thumbnail((512, 512), Image.LANCZOS)
    img.save(dst, "PNG", optimize=True)


def build_sheet() -> None:
    cell = 150
    cols = 6
    names = sorted(OUT_CUT.glob("*.png"))
    rows = (len(names) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cell, rows * (cell + 22)), (247, 247, 245, 255))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(names):
        img = Image.open(path)
        img.thumbnail((cell - 12, cell - 12), Image.LANCZOS)
        cx = (index % cols) * cell
        cy = (index // cols) * (cell + 22)
        sheet.paste(img, (cx + (cell - img.width) // 2, cy + (cell - img.height) // 2), img)
        draw.text((cx + 6, cy + cell + 2), path.stem, fill=(60, 64, 60))
    sheet.save(OUT_CUT.parent / "contact-sheet.png")
    print("contact sheet:", OUT_CUT.parent / "contact-sheet.png")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--sheet-only", action="store_true")
    parser.add_argument("--sleep", type=float, default=6.0)
    args = parser.parse_args()

    if args.sheet_only:
        build_sheet()
        return

    OUT_RAW.mkdir(parents=True, exist_ok=True)
    OUT_CUT.mkdir(parents=True, exist_ok=True)
    targets = [t.strip() for t in args.only.split(",") if t.strip()] or list(PROMPTS)
    creds = load_credentials()
    client = httpx.Client(timeout=90.0, trust_env=False)  # Clash 代理会掐国内 API

    done = failed = 0
    for name in targets:
        slug = NAME_EN[name]
        raw = OUT_RAW / f"{slug}.png"
        cut = OUT_CUT / f"{slug}.png"
        if cut.exists():
            print(f"[skip] {name} 已存在")
            continue
        try:
            print(f"[gen ] {name} ({slug}) ...", flush=True)
            raw.write_bytes(generate_one(client, creds, PROMPTS[name]))
            cutout_white_background(raw, cut)
            done += 1
            print(f"[ok  ] {name} → {cut.name}")
        except Exception as error:  # noqa: BLE001
            failed += 1
            print(f"[fail] {name}: {error}")
        time.sleep(args.sleep)

    print(f"完成 {done} 失败 {failed}")
    build_sheet()


if __name__ == "__main__":
    main()
