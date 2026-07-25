"""确定性质量规则包(阶段 B1,设计 §6)。

每个规则模块交付一个纯函数:物化输入 → ``QualityReportV1``。规则只返回
结构化报告,不直接修改 ORM 状态、不触发供应商调用(§2.2);DB 装配与
持久化由 quality worker(B1.6)与 QualityReportService(B1.2)负责。

- ``q0_input``:Q0 输入一致性对账(§6.1)。
"""
