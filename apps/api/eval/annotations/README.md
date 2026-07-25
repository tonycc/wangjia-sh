# 人工标注与仲裁(阶段 B1)

存放双评分员标签与仲裁结果(`*.jsonl`,每行一条记录),schema 见 `../schemas/human-annotation-v1.json`。

- B1 标签只覆盖技术质量(technical)与 Q2 图像伪影(q2_artifacts),结构语义标签属 B2 另建。
- 评分员/仲裁员只用 alias;输出以 attempt_alias + output_index 引用评测 run 内资产,绝不暴露内部 DB id(设计 §11)。

## 标注流程(Task B1.7,`scripts/build_annotation_sheet.py`)

### 1. 生成空白标注表

```sh
cd apps/api
uv run python scripts/build_annotation_sheet.py \
    --manifest eval/manifests/quality-v2.json \
    --attempt-alias <run 别名,如 b1-baseline-run1> \
    --out runs/annotation/<run>/sheet.csv
```

每个 `(case_id, output_index)` 一行(108 case × 3 次独立 generation = 324 行)。
八格标注,`_a`/`_b`/`_final` 三列族(与 `eval_lib` 打分表约定一致)。
**各列极性不同,按下表逐格判**:

| 格 | 取值 | 含义(极性) |
| --- | --- | --- |
| `decode_ok` | 1/0 | **1=通过**(字节可完整解码);0=解码失败 → quality_technical_decode_failed |
| `format_ok` | 1/0 | **1=通过**(MIME/格式与契约一致);0=格式不符 → quality_technical_format_mismatch |
| `blank_or_solid` | 1/0 | **1=命中**(空白/纯色图)→ quality_technical_blank;0=未见 |
| `overexposed` / `underexposed` | 1/0 | **1=命中**(严重过曝/欠曝)→ 对应 Q2 artifact + technical code;0=未见 |
| `abnormal_border` | 1/0 | **1=命中**(异常边框)→ Q2 abnormal_border;0=未见 |
| `wireframe` | none/local/global | 线框泄漏,必须区分局部/全图(§6.3);none=未见 |
| `corruption` | 1/0 | **1=命中**(图像损坏)→ Q2 corruption;0=未见 |
| `note` | 自由文本 | 仲裁说明(排障用,不进统计口径) |

即:`*_ok` 两列「1=好」,伪影各列「1=有问题」。三态布尔:**留白=未评**。
留白不是共识——漏评行进分歧表,标签为 `unknown`,绝不静默当 pass。

### 2. 双评分员独立标注

两位评分员(alias 制)各自只填 `_a` 或 `_b` 列族,互不可见对方列。B1 只判
技术质量与 Q2 伪影,不要求判断复杂结构语义(Q3 属 B2)。

### 3. 仲裁汇总

```sh
uv run python scripts/build_annotation_sheet.py --adjudicate \
    --sheet runs/annotation/<run>/sheet.csv \
    --rater-a <alias> --rater-b <alias> --adjudicator <alias> \
    --annotations-out eval/annotations/<eval_set>.annotations.jsonl \
    --disagreements-out runs/annotation/<run>/disagreements.csv
```

- 八格全一致 → `status=agree`,final 取共识值(无需仲裁员);
- 任一格分歧或漏评 → 行进**分歧表**;仲裁员对分歧行填写**完整 `_final`
  行**(全部八格,不是只填分歧那一格——定稿语义是整行覆盖,不做逐格
  回落),然后把分歧行**合并回完整标注表**再重跑本步,记录
  `status=adjudicated` + `adjudicator_alias`;
- **`--sheet` 必须始终是完整的 324 行标注表**(与 manifest 的
  Σoutputs_per_case 一致)。行数不符时仲裁直接失败(exit 非 0)——防止
  拿分歧子集当全量静默出标签;确需对部分行仲裁时显式加 `--partial`;
- 产物:annotations JSONL(human-annotation-v1,测试过 schema)+ 分歧表 CSV。
  填表期间的中间 CSV 在 git-ignore 的 `runs/`,定稿 JSONL 才进仓库。

标注的图片本体:评测 run 的生成图一律在对象存储评测目录或 git-ignore 的
`runs/`(§6.4),标注表/JSONL 只用 `attempt_alias + output_index` 引用。
