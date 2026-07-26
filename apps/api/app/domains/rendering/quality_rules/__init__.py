"""确定性质量规则包(阶段 B1,设计 §6)。

每个规则模块交付一个纯函数:物化输入 → ``QualityReportV1``。规则只返回
结构化报告,不直接修改 ORM 状态、不触发供应商调用(§2.2);DB 装配与
持久化由 quality worker(B1.6)与 QualityReportService(B1.2)负责。

- ``q0_input``:Q0 输入一致性对账(§6.1)。
- ``q1_technical``:Q1 技术质量(产物完好性与留痕一致,§6.2)。
- ``q2_artifacts``:Q2 图像伪影 shadow 规则(线框/过曝/欠曝/异常边框/
  损坏,§6.3;阈值 INITIAL 未校准,绝不进入 hard gate)。
"""
