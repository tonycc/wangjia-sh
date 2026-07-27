"""家具俯视贴图素材生成工具（已随阶段 D 归档，实现已删除）。

【已归档 · 不可执行】本工具曾用 LiblibAI star-3-ultra 纯文生图产 24 类家具
俯视贴图，产物已上传 COS `assets/furniture-photos/v2`（小程序
`miniprogram/lib/floorplan/furniture-icons.ts` 的 `FURNITURE_PHOTOS` 引用）。

阶段 D 起 Liblib 协议已删除，本工具的实现（凭证查询、签名、网络请求）已全部
移除，仅保留本说明作为素材来源的考古记录。直接执行或导入调用都会失败。
"""

from __future__ import annotations

_ARCHIVED_NOTICE = (
    "gen_furniture_photos 已随阶段 D 归档：Liblib 协议已删除，"
    "实现已移除，不可执行。"
)


def _archived() -> None:
    raise RuntimeError(_ARCHIVED_NOTICE)


# 历史接口占位：任何导入调用都导向失败。
generate_all = _archived
main = _archived

if __name__ == "__main__":
    _archived()
