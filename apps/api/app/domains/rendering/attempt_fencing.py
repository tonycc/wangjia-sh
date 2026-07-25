"""RenderAttempt fencing(OPT1-13):失联/被抢占执行者遗留 RUNNING attempt 的收敛。

单一事实来源,供两处"scene 被判定不再属于原执行者"的路径共用,保证语义不漂移:

- watchdog ``RenderJobService.reclaim_expired_scene_leases``:超租约+grace 的
  RENDERING 场景重置回 PENDING 重入队前,先把崩溃执行者留下的 RUNNING
  attempt 收敛为 INTERRUPTED;
- worker 收敛 ``_converge_invalid_snapshot_scenes``:抢占过期租约的 RENDERING
  场景并终结时,同步 fencing(第六轮审核 P1 补上的漏洞)——否则慢返回的旧
  worker 会把 attempt 写成 SUCCEEDED,形成"FAILED scene + SUCCEEDED attempt"。

收敛后,旧执行者返回时的终态条件更新 ``WHERE status='RUNNING'``
(pipeline ``_finalize_attempt``)自然 no-op,与场景层 claim token fencing 闭环。
"""

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db import models as db_models


def interrupt_running_attempts(
    db_session: Session,
    scene_id: str,
    *,
    now: datetime,
) -> int:
    """把指定 scene 遗留的 RUNNING attempt 收敛为 INTERRUPTED,返回收敛行数。

    只动 RUNNING 行(幂等:已终态的 attempt 不受影响);调用方负责 commit,
    与各自的场景级写同一事务,保证"scene 换主 + attempt fencing"原子生效。
    """
    result = db_session.execute(
        update(db_models.RenderAttempt)
        .where(
            db_models.RenderAttempt.render_scene_id == scene_id,
            db_models.RenderAttempt.status == "RUNNING",
        )
        .values(status="INTERRUPTED", finished_at=now)
    )
    return result.rowcount
