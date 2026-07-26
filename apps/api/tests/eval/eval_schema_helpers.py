"""eval/schemas 校验助手(阶段 B1 / Task B1.1,设计 §5.3/§6.4/§11)。

为什么不引第三方 jsonschema 库:三份 schema 是我们自己冻结的契约,刻意只用一个小而
明确的子集(type/required/properties/items/enum/const/min/max/pattern/minLength/
additionalProperties)——契约越窄,意外放宽的空间越小。若未来 schema 演化超出该子集,
先评审是否真有必要,再整体替换校验器(测试接口 validate/load_schema 不变)。

(enum/const 仅按标量值相等判断,适用于本批 schema 的字符串取值;Python 的
``1 == True`` 语义意味着布尔/数值混用枚举可能误判,引入非字符串枚举前需先收紧。)

与 Python 契约的关系:quality-report-v1.json 是 QualityReportV1 canonical 文档的另一
种表述,test_quality_report.py 用本模块把黄金 fixture 同时钉在两侧,防止两边各改各的。

FORBIDDEN_MANIFEST_KEYWORDS 供脱敏扫描(§11):manifest/annotation/fixture 一律递归
扫描这些关键词,命中即失败。
"""

import json
import re
from pathlib import Path

SCHEMAS_DIR = Path(__file__).parents[2] / "eval" / "schemas"

# §11 脱敏词表:固定评测集与标签不得出现真实身份线索。
# 使用 "小区|地址" 而非裸 "地址",避免 "对象存储地址" 这类无害表述误伤;
# 手机号用 11 位连续数字正则近似,不枚举具体号码。
FORBIDDEN_MANIFEST_KEYWORDS = (
    "plan_id",
    "planId",
    "openid",
    "tenant_id",
    "phone",
    "手机号",
    "小区",
    "身份证",
)
FORBIDDEN_VALUE_PATTERNS = (re.compile(r"1[3-9]\d{9}"),)  # 手机号形态
# 内容为 hash 的字段(键以 _hash 结尾 **且值整串为小写 hex**)跳过手机号形态
# 扫描:64 位 hex 里出现 11 位连续数字是概率必然的误报,而 hex hash 不可能是
# 手机号。值形状不符(如 _hash 键挂了自由文本)不享受豁免,照常扫描。
_HASH_VALUE_RE = re.compile(r"[0-9a-f]{32,}")

_SUPPORTED_KEYWORDS = {
    "$schema",
    "$id",
    "$ref",
    "$defs",
    "title",
    "description",
    "type",
    "required",
    "properties",
    "items",
    "enum",
    "const",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "pattern",
    "additionalProperties",
    "anyOf",
}

_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def load_schema(name: str) -> dict:
    """按名加载 eval/schemas/<name>.json,并自检只使用受支持的关键子集。"""
    path = SCHEMAS_DIR / f"{name}.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    _assert_supported(schema, path="$")
    return schema


def validate(instance: object, schema: dict, path: str = "$", _root: dict | None = None) -> None:
    """校验 instance 是否满足 schema;不满足抛 AssertionError(pytest 直接显示路径)。

    仅支持本地 ``$ref``(``#/$defs/<name>`` 形态);不解析外部引用。
    """
    if _root is None:
        _root = schema
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/"), f"{path}: 仅支持本地 $defs 引用,得到 {ref!r}"
        name = ref[len("#/$defs/") :]
        assert name in _root.get("$defs", {}), f"{path}: 未定义的 $defs 引用 {name!r}"
        validate(instance, _root["$defs"][name], path, _root)
        return
    if "const" in schema:
        assert instance == schema["const"], (
            f"{path}: const 要求 {schema['const']!r},实际 {instance!r}"
        )
    if "enum" in schema:
        assert instance in schema["enum"], f"{path}: 取值 {instance!r} 不在枚举 {schema['enum']!r}"
    if "anyOf" in schema:
        errors = []
        for branch in schema["anyOf"]:
            try:
                validate(instance, branch, path, _root)
                return
            except AssertionError as exc:  # noqa: PERF203 - 汇总所有分支失败原因
                errors.append(str(exc))
        raise AssertionError(f"{path}: anyOf 全部失败: {errors}")
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        assert any(_TYPE_CHECKS[t](instance) for t in types), (
            f"{path}: 类型 {type(instance).__name__} 不满足 {types}"
        )
    if isinstance(instance, dict):
        _validate_object(instance, schema, path, _root)
    if isinstance(instance, list):
        _validate_array(instance, schema, path, _root)
    if isinstance(instance, str):
        _validate_string(instance, schema, path)
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema:
            assert instance >= schema["minimum"], (
                f"{path}: {instance} < minimum {schema['minimum']}"
            )
        if "maximum" in schema:
            assert instance <= schema["maximum"], (
                f"{path}: {instance} > maximum {schema['maximum']}"
            )


def assert_no_forbidden_content(value: object, path: str = "$", _key: str | None = None) -> None:
    """递归扫描键与字符串值,命中 §11 禁止的身份线索即失败。"""
    if isinstance(value, dict):
        for key, item in value.items():
            for keyword in FORBIDDEN_MANIFEST_KEYWORDS:
                assert keyword not in str(key), f"{path}: 键 {key!r} 夹带禁止内容 {keyword!r}"
            assert_no_forbidden_content(item, f"{path}.{key}", _key=str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            assert_no_forbidden_content(item, f"{path}[{index}]", _key=_key)
    elif isinstance(value, str):
        for keyword in FORBIDDEN_MANIFEST_KEYWORDS:
            assert keyword not in value, f"{path}: 值夹带禁止内容 {keyword!r}"
        if (
            _key is not None
            and _key.endswith("_hash")
            and _HASH_VALUE_RE.fullmatch(value)
        ):
            return
        for pattern in FORBIDDEN_VALUE_PATTERNS:
            assert not pattern.search(value), f"{path}: 值疑似手机号 {value!r}"


def _validate_object(instance: dict, schema: dict, path: str, root: dict) -> None:
    for required_key in schema.get("required", []):
        assert required_key in instance, f"{path}: 缺少必填字段 {required_key!r}"
    properties = schema.get("properties", {})
    for key, value in instance.items():
        if key in properties:
            validate(value, properties[key], f"{path}.{key}", root)
        elif schema.get("additionalProperties", True) is False:
            raise AssertionError(f"{path}: 不允许额外字段 {key!r}")
        elif isinstance(schema.get("additionalProperties"), dict):
            validate(value, schema["additionalProperties"], f"{path}.{key}", root)


def _validate_array(instance: list, schema: dict, path: str, root: dict) -> None:
    if "minItems" in schema:
        assert len(instance) >= schema["minItems"], f"{path}: 元素数 {len(instance)} 过少"
    if "maxItems" in schema:
        assert len(instance) <= schema["maxItems"], f"{path}: 元素数 {len(instance)} 过多"
    item_schema = schema.get("items")
    if isinstance(item_schema, dict):
        for index, item in enumerate(instance):
            validate(item, item_schema, f"{path}[{index}]", root)


def _validate_string(instance: str, schema: dict, path: str) -> None:
    if "minLength" in schema:
        assert len(instance) >= schema["minLength"], f"{path}: 字符串过短 {instance!r}"
    if "maxLength" in schema:
        assert len(instance) <= schema["maxLength"], f"{path}: 字符串过长"
    if "pattern" in schema:
        assert re.fullmatch(schema["pattern"], instance), (
            f"{path}: {instance!r} 不匹配 pattern {schema['pattern']!r}"
        )


def _assert_supported(node: object, path: str) -> None:
    """递归自检 schema 只声明受支持的关键子集,防止悄悄引入未实现的语义。

    只校验**值为子 schema 的位置**:properties 下的键是字段名而非关键字,
    需要跳过一层直接检查其子 schema。
    """
    if isinstance(node, dict):
        for key, item in node.items():
            # properties/$defs 下的键是字段名/定义名而非关键字,跳过一层直接检查子 schema
            if key in ("properties", "$defs") and isinstance(item, dict):
                for child_name, child_schema in item.items():
                    _assert_supported(child_schema, f"{path}.{key}.{child_name}")
                continue
            if key not in _SUPPORTED_KEYWORDS:
                raise AssertionError(f"{path}: schema 使用未支持的关键字 {key!r}")
            _assert_supported(item, f"{path}.{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _assert_supported(item, f"{path}[{index}]")
