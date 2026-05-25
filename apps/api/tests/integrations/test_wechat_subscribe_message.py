import pytest

from app.integrations.wechat.subscribe_message import (
    RenderDoneSubscribeMessage,
    WechatSubscribeMessageClient,
    WechatSubscribeMessageError,
)


def test_wechat_subscribe_message_client_requires_credentials() -> None:
    client = WechatSubscribeMessageClient(app_id=None, app_secret=None)

    with pytest.raises(WechatSubscribeMessageError, match="微信 AppID 或 AppSecret 未配置"):
        client.send_render_done(
            RenderDoneSubscribeMessage(
                completed_scene_count=2,
                openid="mock-openid-subscribe-001",
                page="/pages/plan-search/index",
                status="SUCCEEDED",
                template_id="template-render-done",
            )
        )
