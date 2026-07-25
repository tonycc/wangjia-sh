# 人工标注与仲裁(阶段 B1)

存放双评分员标签与仲裁结果(`*.jsonl`,每行一条记录),schema 见 `../schemas/human-annotation-v1.json`。

- Task B1.7 生成标注表、分歧表与仲裁结果;B1 标签只覆盖技术质量(technical)与 Q2 图像伪影(q2_artifacts),结构语义标签属 B2 另建。
- 评分员/仲裁员只用 alias;输出以 attempt_alias + output_index 引用评测 run 内资产,绝不暴露内部 DB id(设计 §11)。
