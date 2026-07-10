"""对象存储(COS/MinIO,S3 兼容)连通自测:上传 → 预签名 → 公网校验 → 下载校验。

填好 .env 真实密钥后运行:
    .venv/bin/python scripts/check_object_storage.py

验证的正是控制图给 LiblibAI 的那条链路(signed_url 预签名 → 公网 https → 可下载)。
不打印任何密钥;任一步失败会给出定位提示。
"""

import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.outbound_url import validate_public_https_url  # noqa: E402
from app.core.storage import build_storage  # noqa: E402

PROBE_PATH = "_healthcheck/cos-probe.txt"
PROBE_BODY = b"cos-connectivity-probe"


def main() -> int:
    settings = get_settings()
    storage = build_storage(settings)
    print(
        f"backend={settings.object_storage_backend} "
        f"bucket={settings.object_storage_bucket} "
        f"endpoint={settings.object_storage_endpoint_url} "
        f"region={settings.object_storage_region}"
    )

    # 1) 上传(凭据/桶名/地域/权限任一错,这步就会失败)
    try:
        stored = storage.put_bytes(PROBE_PATH, "text/plain", PROBE_BODY)
    except Exception as error:  # noqa: BLE001
        print(
            f"❌ 上传失败(检查 SecretId/SecretKey、桶名、地域、写权限): "
            f"{type(error).__name__}: {error}"
        )
        return 1
    print("✓ 上传 OK")

    # 2) 预签名(控制图给 LiblibAI 用的就是这个)
    signed = getattr(storage, "signed_url", None)
    if not callable(signed):
        print("❌ 该 storage 无 signed_url(非 s3 后端?)")
        return 1
    url = signed(PROBE_PATH, 300)
    parts = urlsplit(url)
    print(f"✓ 预签名 scheme={parts.scheme} host={parts.netloc}")
    if not url.startswith("https://"):
        print("❌ 预签名非 https —— endpoint 必须是 https://cos.<region>.myqcloud.com")
        return 1

    # 3) 公网 https 校验(LiblibAI 适配器 _control_url 会做同样的校验)
    try:
        validate_public_https_url(url)
    except Exception as error:  # noqa: BLE001
        print(f"❌ 未过公网校验(域名解析到内网/保留地址?): {error}")
        return 1
    print("✓ 过公网 https 校验(LiblibAI 可 fetch)")

    # 4) 实际下载校验(桶策略/防盗链/签名不匹配会在这步暴露)
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:  # noqa: S310 — 预签名自有域,非用户输入
            body = resp.read()
    except Exception as error:  # noqa: BLE001
        print(f"❌ 预签名下载失败(桶策略/防盗链/签名版本?): {type(error).__name__}: {error}")
        return 1
    if body != PROBE_BODY:
        print(f"❌ 下载内容不一致: {body!r}")
        return 1

    print("✓ 预签名下载校验通过")
    print(f"\n🎉 对象存储连通正常,控制图链路可用。探针文件: {stored.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
