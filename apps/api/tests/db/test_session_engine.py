from app.db.session import create_database_engine


def test_engine_hides_parameters_in_errors() -> None:
    """报错文本会进入日志，不能带手机号等参数。"""
    engine = create_database_engine()
    assert engine.hide_parameters
    engine.dispose()
