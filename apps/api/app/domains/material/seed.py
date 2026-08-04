from __future__ import annotations

from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.material.models import (
    MaterialCategory,
    MaterialTag,
    MaterialTagGroup,
)

_MATERIAL_SEED_NAMESPACE = UUID("625cd9ec-206b-42f2-8a30-440f8404c7cb")

DEFAULT_MATERIAL_CATEGORIES: tuple[dict[str, object], ...] = (
    {
        "code": "sanitary_hardware",
        "name": "卫浴五金",
        "description": "卫浴洁具、五金及配套设备",
        "children": (
            ("bathroom_faucet", "卫浴五金龙头"),
            ("sanitary_ware", "洁具"),
            ("shower_screen", "淋浴花洒"),
            ("bathroom_heater", "浴霸"),
            ("water_heater", "热水器"),
            ("sink", "水槽"),
            ("floor_drain", "地漏"),
            ("bathroom_accessories", "卫浴配件"),
            ("bathroom_cabinet", "卫浴柜"),
        ),
    },
    {
        "code": "kitchen_bath_appliance",
        "name": "厨卫电器",
        "description": "厨房及卫浴空间使用的电器设备",
        "children": (
            ("range_hood", "油烟机"),
            ("stove", "灶具"),
            ("sterilizer", "消毒柜"),
            ("dishwasher", "洗碗机"),
            ("refrigerator", "冰箱"),
            ("water_purifier", "净水器"),
            ("other_kitchen_appliance", "厨房电器其它"),
            ("wall_mounted_boiler", "壁挂炉"),
            ("waste_disposer", "垃圾处理器"),
            ("microwave", "微波炉"),
            ("air_conditioner", "空调"),
        ),
    },
    {
        "code": "interior_hard_finish",
        "name": "室内装修材料/硬装",
        "description": "室内墙面、地面、门及石材等硬装材料",
        "children": (
            ("wood_flooring", "木地板"),
            ("interior_door", "门"),
            ("interior_wall_paint", "内墙涂料"),
            ("base_material", "基层材料"),
            ("wallpaper", "壁纸"),
            ("wood_veneer", "木饰面"),
            ("wallcovering", "墙布"),
            ("interior_wall_floor_tile", "瓷砖"),
            ("stone", "石材"),
            ("metal_decor", "金属装饰件"),
            ("surface_finish", "饰面材料"),
            ("tile_grout", "美缝"),
            ("hardware", "五金"),
            ("lighting", "灯具"),
            ("switch_socket", "开关插座"),
            ("weak_current", "弱电/对讲"),
            ("electrical_accessories", "电气配件"),
        ),
    },
)

DEFAULT_MATERIAL_TAG_GROUPS: tuple[dict[str, object], ...] = (
    {
        "code": "origin",
        "name": "来源属性",
        "description": "标记产品的国产或进口来源",
        "tags": (
            ("domestic", "国产"),
            ("imported", "进口"),
        ),
    },
    {
        "code": "material_section",
        "name": "适用部位",
        "description": "标记产品的墙面或地面适用部位",
        "tags": (
            ("wall", "墙砖"),
            ("floor", "地面砖"),
        ),
    },
)


def material_seed_id(tenant_id: str, entity: str, code: str) -> str:
    return str(
        uuid5(
            _MATERIAL_SEED_NAMESPACE,
            f"{tenant_id}:{entity}:{code}",
        )
    )


def seed_default_material_catalog(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> None:
    _seed_categories(db_session, tenant_id)
    _seed_tag_groups(db_session, tenant_id)
    db_session.commit()


def _seed_categories(db_session: Session, tenant_id: str) -> None:
    existing_by_code = {
        category.code: category
        for category in db_session.scalars(
            select(MaterialCategory).where(
                MaterialCategory.tenant_id == tenant_id
            )
        ).all()
    }

    for root_index, category_data in enumerate(
        DEFAULT_MATERIAL_CATEGORIES, start=1
    ):
        root_code = str(category_data["code"])
        root = existing_by_code.get(root_code)
        if root is None:
            root = MaterialCategory(
                id=material_seed_id(tenant_id, "category", root_code),
                tenant_id=tenant_id,
                code=root_code,
                name=str(category_data["name"]),
                parent_id=None,
                sort_order=root_index * 10,
                description=str(category_data["description"]),
            )
            db_session.add(root)
            db_session.flush()
            existing_by_code[root_code] = root
        elif root.deleted_at is not None:
            continue

        children = category_data["children"]
        assert isinstance(children, tuple)
        for child_index, (child_code, child_name) in enumerate(
            children, start=1
        ):
            if child_code in existing_by_code:
                continue
            child = MaterialCategory(
                id=material_seed_id(tenant_id, "category", child_code),
                tenant_id=tenant_id,
                code=child_code,
                name=child_name,
                parent_id=root.id,
                sort_order=child_index * 10,
                description=None,
            )
            db_session.add(child)
            existing_by_code[child_code] = child
        db_session.flush()


def _seed_tag_groups(db_session: Session, tenant_id: str) -> None:
    existing_groups_by_code = {
        group.code: group
        for group in db_session.scalars(
            select(MaterialTagGroup).where(
                MaterialTagGroup.tenant_id == tenant_id
            )
        ).all()
    }
    existing_tags_by_code = {
        tag.code: tag
        for tag in db_session.scalars(
            select(MaterialTag).where(MaterialTag.tenant_id == tenant_id)
        ).all()
    }

    for group_index, group_data in enumerate(
        DEFAULT_MATERIAL_TAG_GROUPS, start=1
    ):
        group_code = str(group_data["code"])
        group = existing_groups_by_code.get(group_code)
        if group is None:
            group = MaterialTagGroup(
                id=material_seed_id(tenant_id, "tag-group", group_code),
                tenant_id=tenant_id,
                code=group_code,
                name=str(group_data["name"]),
                description=str(group_data["description"]),
                sort_order=group_index * 10,
                status="active",
            )
            db_session.add(group)
            db_session.flush()
            existing_groups_by_code[group_code] = group
        elif group.deleted_at is not None:
            continue

        tags = group_data["tags"]
        assert isinstance(tags, tuple)
        for tag_index, (tag_code, tag_name) in enumerate(tags, start=1):
            if tag_code in existing_tags_by_code:
                continue
            tag = MaterialTag(
                id=material_seed_id(tenant_id, "tag", tag_code),
                tenant_id=tenant_id,
                group_id=group.id,
                code=tag_code,
                name=tag_name,
                description=None,
                sort_order=tag_index * 10,
                status="active",
            )
            db_session.add(tag)
            existing_tags_by_code[tag_code] = tag
        db_session.flush()
