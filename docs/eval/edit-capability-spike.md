# 编辑模型能力发现 spike 协议（OPT1-11 / 方案 S3）

**不写死型号。** 编辑系模型代际演进快，本 spike 探明当前可用型号与参数行为，探明后经
AiModelConfig 配置接入（零代码变更）。编辑模式默认关闭（`render_mode` 未配置即 `reference`）。

## 探测清单（逐项人工填，双人核对）

| 探测项 | 方法 | 结论 |
|--------|------|------|
| 可用编辑模型清单 | 查供应商当前文档/控制台（脚本不硬编码） | 待填 |
| 语义结构保持 | spike 输出与 control.png 对照：墙/门/窗位置是否保持 | 待填 |
| 多图输入及顺序 | 手工：control_maps 多图（OPT2-4 启用），观察顺序对语义/默认比例影响 | 待填 |
| `prompt_extend=false/true` 对忠实度影响 | 脚本 prompt_extend_on/off 两组对照 | 待填 |
| 固定 seed 实际波动 | 脚本 seed_repeat_1/2/3 三次对照（seed 仅相对稳定） | 待填 |
| 输入尺寸/文件大小/输出比例 | 手工：改 --size 与控制图尺寸，记录输出比例 | 待填 |
| 时延/价格/限流 | probes.json 的 elapsed_ms + 供应商计费页 + 并发压测 | 待填 |

脚本自动覆盖 prompt_extend 对照、seed 波动、时延；多图/尺寸/价格/限流走手工步骤
（单图适配器不为探测扩容——多图随 OPT2-4）。

## 运行

```sh
uv run python scripts/spike_edit_capability.py --out runs/edit-spike \
    --protocol ali_multimodal --endpoint <url> --model <candidate-model-id> --api-key <key>
```

产物：`control.png`（语义控制图）、`<label>.png`（各探测组输出）、`probes.json`
（时延/seed 回显/usage/错误）。

## 选型落地（探明后，零代码变更）

据实测选定型号与参数，配置 AiModelConfig（管理端或直接 DB）：

- `model_id` = 选定的编辑模型 id
- `parameters_json.render_mode` = `"edit"`（切指令式 prompt 口吻）
- `parameters_json.extra_parameters` = 探明的最优编辑参数，如
  `{"prompt_extend": false, "seed": 42, "watermark": false}`（经 ali 适配器透传下发）

能力矩阵（`integrations/ai_render/capabilities.py`）在配置时校验：edit 配到不支持编辑的
协议、或声明协议不支持的 `control_map_role`，均 422 拒绝。

## 与 AB 的关系

编辑 vs 参考图 = 两次跑批（唯一差异 `--render-mode`，其余全同）：

```sh
# --use-default-model 读系统已配置的租户默认模型(免重敲凭据);或显式 --endpoint/--model/--api-key
uv run python scripts/run_eval.py --tier full --renderer real --use-default-model --render-mode reference --label ref --out runs/ref
uv run python scripts/run_eval.py --tier full --renderer real --use-default-model --render-mode edit --label edit --out runs/edit
uv run python scripts/score_eval.py --run runs/ref --out docs/eval/results/ref.md
uv run python scripts/score_eval.py --run runs/edit --out docs/eval/results/edit.md
```

两份汇总并排 = 单变量 AB。逐房间通过率/比例忠实提升达门槛则运营切 `render_mode=edit`。
可与 OPT1-10 的 lineart/semantic AB 组合，但**每次只动一个变量**（先定控制图风格，再定渲染模式）。
