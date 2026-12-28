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


def _load_script(name: str):
    """加载 database/ 下的独立脚本（它们不是包，只能按文件路径加载）。"""
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "database" / name
    spec = importlib.util.spec_from_file_location(f"_db_script_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestAltareDeploySafety:
    """Altare 是「从 GitHub 构建后替换代码目录」的部署方式，要守住两条线。

    Altare 每次部署都先把新代码解到 <应用目录>/.altare/stage/，在里面跑 build
    command，再把 stage 里 **git 没跟踪的顶层目录**（instance/ 正好被
    .gitignore 了）整份替换到线上目录：

        rm -rf "$H/instance"; mv stage/instance "$H/instance"

    于是在 stage 里建库，这个刚建好的空库会被换到线上，真实数据当场被清空。
    init_db.py 的自检就是为这条线加的。
    """

    @staticmethod
    def _make_stage(tmp_path: Path) -> Path:
        """搭一个 Altare 暂存目录的目录结构，返回 stage 路径。"""
        altare = tmp_path / ".altare"
        stage = altare / "stage"
        stage.mkdir(parents=True)
        (altare / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        return stage

    def test_stage_dir_is_detected(self, tmp_path):
        init_db = _load_script("init_db.py")
        assert init_db.in_altare_stage(self._make_stage(tmp_path)) is True

    def test_normal_project_dir_is_not_stage(self, tmp_path):
        init_db = _load_script("init_db.py")
        assert init_db.in_altare_stage(tmp_path) is False

    def test_init_db_refuses_to_run_in_stage(self, tmp_path):
        """线上已有库时，在 stage 里跑建库脚本必须跳过，且不留空 instance/。"""
        import shutil
        import subprocess
        import sys

        project = Path(__file__).resolve().parent.parent
        stage = self._make_stage(tmp_path)
        (stage / "database").mkdir()
        shutil.copy(project / "database" / "init_db.py", stage / "database" / "init_db.py")
        # 模拟 build command 里的 mkdir -p instance
        (stage / "instance").mkdir()
        # 线上已经有库了
        live_db = tmp_path / "instance" / "campus.db"
        live_db.parent.mkdir(parents=True)
        live_db.write_text("线上真实数据", encoding="utf-8")

        result = subprocess.run(
            [sys.executable, "database/init_db.py"],
            cwd=stage,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "跳过建库" in result.stdout
        # 空目录也要清掉：它只要存在，部署切换时就会被换到线上
        assert not (stage / "instance").exists()
        # 线上真实数据一个字节都不能动
        assert live_db.read_text(encoding="utf-8") == "线上真实数据"

    def test_init_db_in_stage_builds_at_live_location(self, tmp_path):
        """全新部署（线上还没有库）时，库要建在线上位置，而不是 stage 里。"""
        import shutil
        import subprocess
        import sys

        project = Path(__file__).resolve().parent.parent
        stage = self._make_stage(tmp_path)
        (stage / "database").mkdir()
        for name in ("init_db.py", "schema.sql", "seed.sql"):
            shutil.copy(project / "database" / name, stage / "database" / name)
        (stage / "instance").mkdir()

        result = subprocess.run(
            [sys.executable, "database/init_db.py"],
            cwd=stage,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        # 库建在线上位置
        live_db = tmp_path / "instance" / "campus.db"
        assert live_db.exists()
        # stage 里不能留 instance/，否则部署切换时它会顶掉线上
        assert not (stage / "instance").exists()

    def test_if_missing_is_idempotent(self, tmp_path):
        """--if-missing：库已存在就当没事发生，退出码 0。

        部署脚本（Start command）要用它，否则每次部署都因为
        「数据库已存在」退出码 1 而失败。
        """
        import shutil
        import subprocess
        import sys

        project = Path(__file__).resolve().parent.parent
        work = tmp_path / "app"
        (work / "database").mkdir(parents=True)
        for name in ("init_db.py", "schema.sql", "seed.sql"):
            shutil.copy(project / "database" / name, work / "database" / name)
        db_path = work / "instance" / "campus.db"

        first = subprocess.run(
            [sys.executable, "database/init_db.py", "--if-missing"],
            cwd=work, capture_output=True, text=True,
        )
        assert first.returncode == 0, first.stdout + first.stderr
        assert db_path.exists()

        second = subprocess.run(
            [sys.executable, "database/init_db.py", "--if-missing"],
            cwd=work, capture_output=True, text=True,
        )
        assert second.returncode == 0, second.stdout + second.stderr
        assert "数据库已存在，跳过" in second.stdout

        # 不加 --if-missing 时仍然按老规矩退出码 1
        third = subprocess.run(
            [sys.executable, "database/init_db.py"],
            cwd=work, capture_output=True, text=True,
        )
        assert third.returncode == 1
        assert "数据库已存在" in third.stdout

    def test_migrate_follows_database_url(self, tmp_path, monkeypatch):
        """迁移脚本要跟应用连同一个库，口径与 resolve_db_url 一致。"""
        migrate = _load_script("migrate.py")
        project_root = Path(__file__).resolve().parent.parent

        monkeypatch.setenv("DATABASE_URL", "sqlite:////srv/data/campus.db")
        assert migrate.default_db_path() == Path("/srv/data/campus.db")

        monkeypatch.setenv("DATABASE_URL", "sqlite:///instance/campus.db")
        assert migrate.default_db_path() == project_root / "instance" / "campus.db"

        monkeypatch.setenv("DATABASE_URL", "/srv/data/campus.db")
        assert migrate.default_db_path() == Path("/srv/data/campus.db")

        monkeypatch.delenv("DATABASE_URL", raising=False)
        assert migrate.default_db_path() == project_root / "instance" / "campus.db"


class TestAltareEnvFallback:
    """平台自动注入 ALTARE_ENV=production，不认它就会落到 development 配置。

    development 配置意味着：SECRET_KEY 用源码里的默认值（公开在仓库里，
    任何人都能伪造管理员会话）、Cookie 不带 Secure、出错时不是友好错误页。
    """

    def test_altare_env_selects_production(self, monkeypatch):
        from app.config import ProductionConfig, get_config

        monkeypatch.delenv("FLASK_ENV", raising=False)
        monkeypatch.setenv("ALTARE_ENV", "production")
        assert get_config() is ProductionConfig

    def test_flask_env_takes_precedence(self, monkeypatch):
        from app.config import DevelopmentConfig, get_config

        monkeypatch.setenv("FLASK_ENV", "development")
        monkeypatch.setenv("ALTARE_ENV", "production")
        assert get_config() is DevelopmentConfig

    def test_no_env_falls_back_to_development(self, monkeypatch):
        from app.config import DevelopmentConfig, get_config

        monkeypatch.delenv("FLASK_ENV", raising=False)
        monkeypatch.delenv("ALTARE_ENV", raising=False)
        assert get_config() is DevelopmentConfig
