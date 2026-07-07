"""OPT4-3 T3:控制图公网签名 URL 供给逻辑(_control_signed_url)。"""

from app.domains.rendering.pipeline import RenderPipeline


def _pipe(storage: object, expire: int = 1800) -> RenderPipeline:
    return RenderPipeline(
        db_session=None, renderer=None, storage=storage,  # type: ignore[arg-type]
        control_url_expire_seconds=expire,
    )


def test_signed_url_returned_for_public_https() -> None:
    class PublicStorage:
        def __init__(self) -> None:
            self.calls: list[tuple[str, int]] = []

        def signed_url(self, path: str, expires_seconds: int) -> str:
            self.calls.append((path, expires_seconds))
            return f"https://cdn.example.com/{path}?sig=abc&exp=1"

    storage = PublicStorage()
    pipe = _pipe(storage, expire=1800)
    url = pipe._control_signed_url("render-jobs/j/control-maps/s/1.png")
    assert url == "https://cdn.example.com/render-jobs/j/control-maps/s/1.png?sig=abc&exp=1"
    assert storage.calls == [("render-jobs/j/control-maps/s/1.png", 1800)]


def test_local_file_url_yields_none() -> None:
    # LocalDirStorage/MinIO file:// 非公网 → liblib 拉不到,不传(适配器届时明确报错)
    class LocalStorage:
        def signed_url(self, path: str, expires_seconds: int) -> str:
            return f"file:///data/{path}"

    assert _pipe(LocalStorage())._control_signed_url("p.png") is None


def test_storage_without_signed_url_yields_none() -> None:
    class BareStorage:
        pass

    assert _pipe(BareStorage())._control_signed_url("p.png") is None


def test_signing_exception_does_not_break_render() -> None:
    class BrokenStorage:
        def signed_url(self, path: str, expires_seconds: int) -> str:
            raise RuntimeError("signing backend down")

    # 签名失败退回 bytes 路径(ali/openai 不受影响),不抛出
    assert _pipe(BrokenStorage())._control_signed_url("p.png") is None


def test_none_storage_yields_none() -> None:
    assert _pipe(None)._control_signed_url("p.png") is None
