# 固定评测集 manifests(阶段 B1)

存放脱敏固定评测 manifest,schema 见 `../schemas/eval-manifest-v1.json`。

- Task B1.7 将冻结不少于 100 case 的 `quality-v1.json`(分层:空间类型/户型形状/机位/遮挡/风格/画幅;calibration/holdout 按户型隔离,建议 70/30;每模型配置每 case 不少于 3 次输出)。
- manifest 只含 case_id、alias、SceneSpec 内容 hash、分层维度、split 与输出次数——禁止 plan id、tenant id、openid、小区、地址、手机号或任何用户身份(设计 §11,测试递归扫描)。
- 原始图片与生成图一律写对象存储评测目录或 git-ignore 的 `runs/`,不进仓库。
