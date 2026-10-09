# 固定评测集 manifests(阶段 B1)

存放脱敏固定评测 manifest,schema 见 `../schemas/eval-manifest-v1.json`。

- manifest 只含 case_id、alias、SceneSpec 内容 hash、分层维度、split 与输出次数——禁止 plan id、tenant id、openid、小区、地址、手机号或任何用户身份(设计 §11,测试递归扫描)。
- 原始图片与生成图一律写对象存储评测目录或 git-ignore 的 `runs/`,不进仓库。

## `quality-v2.json`(eval_set = `q0-q2-baseline-v2`,Task B1.7 冻结)

> v1(`q0-q2-baseline-v1`)已被 v2 取代、不再提交:代码评审发现柱可能与
> 机位/主视线碰撞(见下「occlusion」行),规避逻辑改变生成器几何,按
> 「内容变化即升名」纪律整体重冻结。

108 case,来自程序化生成器 `scripts/build_eval_corpus.py`(核心逻辑
`scripts/eval_corpus.py`,种子 `DEFAULT_SEED=20260726`)。**真实用户户型不进
固定评测集(§11)**:全部 case 是确定性合成的脱敏几何,夹具 JSON 在
`../fixtures/generated/<case_id>.json`(与既有 `cache-*` 夹具同形状:
alias/strata/meta/rooms/walls/openings/elements,mm 制 LS2 折线)。

- `scene_spec_hash` = `canonical_json_sha256(夹具)`(quality_report 全链唯一
  helper 的 canonical JSON SHA-256 口径,测试重算钉住)。
- `outputs_per_case = 3`:每模型配置每 case 3 次**独立 generation 调用**;
  wan2.7 不支持 seed(设计 §3.3),重复维度就是独立调用本身,不把请求 seed
  当作重复维度。真实跑批在 B1.8(`scripts/run_eval.py`),本目录只冻结集合。
- 重建 / 校验:`uv run python scripts/build_eval_corpus.py`(全量落盘)、
  `--check`(CI 口径:提交产物与生成器漂移即失败)。改生成器参数 = 换语料,
  必须升 eval_set 名,不原地改。

### 分层词表(§6.4 六维)

| 维度 | 取值 | 说明 |
| --- | --- | --- |
| `space_type` | living_room / bedroom / second_bedroom / kids_room / study / kitchen / bathroom / walk_in_closet | 与 `FURNITURE_CATALOG` 房间键空间对齐(second_bedroom 归「卧室」几何族,小面宽档) |
| `layout_shape` | rectangle / narrow / l_shape / small | narrow=宽深比 ≥2.2 长条;l_shape=角部凹缺口;small=≤6 m² 极限小间 |
| `camera` | heuristic / corner / mid_wall / door_side | heuristic=生产默认最深内点法;后三种是用户机位(`camera_params` 覆盖),生成期即过生产 `validate_user_camera_xy` 建单闸 |
| `occlusion` | none / partial / heavy | 主房间内结构柱数:0 / 1 / 2(450mm 断面)。柱**永不包住相机 eye/target、不横穿 eye→target 主视线**(>1mm 容差,擦边放行),柱-柱保持 ≥60mm bbox 净距——生成期拒绝重抽,测试逐 case 断言 |
| `style` | modern_minimal / cream / log_wood / new_chinese | 风格模板键空间(modern_minimal 与生产 seed `StyleTemplate.code` 对齐);Q0-Q2 为名义维度——几何/技术规则与风格无关,风格只影响 B1.8 跑批的 prompt/参考图。**注意**:生产 seed 目前只有 modern_minimal/warm_wood/light_luxury,后三个键的生产模板映射是 B1.8 的前置项(见 eval_corpus.STYLE_NAMES 的 TODO) |
| `aspect` | landscape / portrait / square | 1280×960 / 960×1280 / 1280×1280(schema 枚举) |

**分层矩阵(非全笛卡尔)**:family 级固定 18 个 `(space, layout)` 对
(`eval_corpus.FAMILY_MATRIX`),覆盖:每个空间 ≥1 family;narrow 档
living/bedroom/study/kitchen;small 档 second_bedroom/kids_room/study/
bathroom/walk_in_closet;l_shape 档 living/bedroom/kitchen。每 family 6 个变体,
`(camera, occlusion, style, aspect)` 错相位轮转(近正交),每 family ≥3 种
机位。测试断言:六维词表全覆盖、上述关键组合存在、重遮挡客厅存在、两个
split 各覆盖 ≥5 种空间。

### 户型隔离与 split(§6.4「同一户型的变体不能跨 calibration/holdout」)

- case_id 命名纪律:`gen-<famNN>-<space>-<camera>-<aspect>`(aspect 取首字母
  l/p/s;同 family 撞名加 `-vN` 尾牌)。family 前缀提取的唯一口径是
  `eval_corpus.family_of_case`,测试断言无 family 跨 split。
- split 分配:`family_split(family_index)` = SHA-256(`SPLIT_SALT|famNN`)高位
  < 70% → calibration,纯 family 序号函数,增删变体不影响既有归属。
  `SPLIT_SALT = quality-v1-035`(版本化域分离值;重排语料先 bump)。
- 实际分布:13/18 family calibration → **78 calibration / 30 holdout**
  (72.2% ≈ 70/30,测试容差带 60%~80%)。

### `q3-pilot-30-v1.json`

本轮 Q3 无人工 shadow pilot 的独立子集：10 个不同 family case，每 case 固定 3 次独立
generation，共 **30 个输出**；其中 7 个 case 沿用 calibration split、3 个沿用 holdout split。
split 只保留来源与未来扩样追溯，不在本轮做人工标注、Prompt 校准或正式 holdout 对比。
该文件不替代 `quality-v2.json` 的正式 ≥100 case 评测集，结果固定为 `EXTEND`。

### Q1/Q2 程序化负样本

`../negatives/manifest.json` 登记 8 个确定性负样本(name / category /
expected_issue_code / content_sha256):线框全图、线框局部、过曝、欠曝、
黑边 letterbox、损坏色块(Q2 五类)+ 纯色空白、截断文件(Q1)。PNG 字节由
生成器确定性产出,写 git-ignore 的 `../negatives/runs/`——仓库只存清单与
hash(§6.4)。expected_issue_code 全部引用 `error_codes` 稳定常量,供 B1.8
统计规则命中率(误杀/漏检)作 ground truth。

## M3 冻结输入要求

离线渲染评测不再调用旧布局求解、prepare 或 SceneSpec 构建器。夹具必须通过 `frozen_scene_specs` 按房间 ID 提供完整、哈希有效的 SceneSpec V2；缺少时明确失败，不做自动生成回退。`../fixtures/sample-convex-01.json` 是可离线回放的脱敏样本；仅含几何的旧 corpus 需要补充冻结输入后再渲染。
