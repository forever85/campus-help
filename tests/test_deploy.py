"""部署相关自检：数据库路径解析、库文件健康检查、数据库不可用时的响应。

对应线上事故：`sqlite3.OperationalError: unable to open database file`。
这句报错在 SQLite 里有三种完全不同的成因（库文件缺失 / 路径不对 / 权限不对），
报错文字一模一样，所以这三件事都要能被自动检查出来，而不是靠人肉猜。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import resolve_db_url, resolve_upload_dir, sqlite_db_path
from app.utils.db_health import check_sqlite_health


class TestResolveDbUrl:
    """相对路径必须钉在项目根目录，不能跟着进程工作目录跑。"""

    def test_relative_path_resolves_to_project_root(self):
        uri = resolve_db_url("sqlite:///instance/campus.db")
        path = sqlite_db_path(uri)
        assert path.is_absolute()
        assert path.parts[-2:] == ("instance", "campus.db")

    def test_absolute_path_kept_as_is(self):
        uri = resolve_db_url("sqlite:////srv/data/campus.db")
        assert sqlite_db_path(uri) == Path("/srv/data/campus.db")

    def test_bare_path_treated_as_sqlite_file(self):
        uri = resolve_db_url("/srv/data/campus.db")
        assert uri.startswith("sqlite:///")
        assert sqlite_db_path(uri) == Path("/srv/data/campus.db")

    def test_memory_db_left_untouched(self):
        assert resolve_db_url("sqlite:///:memory:") == "sqlite:///:memory:"
        assert sqlite_db_path("sqlite:///:memory:") is None

    def test_empty_falls_back_to_instance_db(self):
        path = sqlite_db_path(resolve_db_url(None))
        assert path.name == "campus.db"
        assert path.parent.name == "instance"

    def test_other_dialect_passes_through(self):
        assert resolve_db_url("postgresql://u:p@host/db") == "postgresql://u:p@host/db"

    def test_upload_dir_relative_to_project_root(self):
        assert Path(resolve_upload_dir("uploads")).is_absolute()
        assert Path(resolve_upload_dir("/var/www/uploads")) == Path("/var/www/uploads")


class TestDbHealth:
    """三种成因要能各自被认出来。"""

    def test_missing_directory(self, tmp_path):
        health = check_sqlite_health(tmp_path / "no" / "dir" / "campus.db")
        assert not health.ok
        assert any("目录不存在" in text for _, text in health.items)

    def test_missing_file_points_at_init_script(self, tmp_path):
        health = check_sqlite_health(tmp_path / "campus.db")
        assert not health.ok
        assert any("init_db.py" in text for _, text in health.items)

    def test_empty_db_detected(self, tmp_path):
        """SQLite 会在目录存在时自动建空库，这个"假好"的状态要认出来。"""
        db_path = tmp_path / "campus.db"
        sqlite3.connect(db_path).close()
        health = check_sqlite_health(db_path)
        assert not health.ok
        assert any("空的" in text for _, text in health.items)

    def test_healthy_db_passes(self, app):
        db_path = sqlite_db_path(app.config["SQLALCHEMY_DATABASE_URI"])
        health = check_sqlite_health(db_path)
        assert health.ok, health.render()


class TestDbUnavailableResponse:
    """库打不开时给一句人话，而不是把堆栈甩给用户（FR-L05）。"""

    def _app_with_broken_db(self, tmp_path):
        from app import create_app

        missing_dir = tmp_path / "missing"
        return create_app(
            "testing",
            config_overrides={
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{missing_dir / 'campus.db'}",
                "WTF_CSRF_ENABLED": False,
            },
        )

    def test_page_returns_friendly_error(self, tmp_path):
        application = self._app_with_broken_db(tmp_path)
        resp = application.test_client().get("/")
        assert resp.status_code == 500
        body = resp.get_data(as_text=True)
        assert "数据库暂时不可用" in body

    def test_page_does_not_leak_path_or_traceback(self, tmp_path):
        application = self._app_with_broken_db(tmp_path)
        body = application.test_client().get("/").get_data(as_text=True)
        assert "Traceback" not in body
        assert str(tmp_path) not in body

    def test_api_returns_unified_structure(self, tmp_path):
        application = self._app_with_broken_db(tmp_path)
        resp = application.test_client().get("/api/categories")
        assert resp.status_code == 500
        data = resp.get_json()
        assert data["code"] == 50001
        assert "数据库暂时不可用" in data["message"]
