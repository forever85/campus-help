"""应用工厂。

约定：
  * 所有扩展在 create_app 里初始化，蓝图用 register_blueprint 挂载；
  * 业务错误（app/utils/errors.py）统一在这里转成响应；
  * 数据库结构由 database/schema.sql 决定，应用**不建表**；
  * 但启动时会补跑 database/migrations/ 里编号大于 user_version 的迁移
    （见 app/db_migrate.py）——托管平台没有 shell，没人跑得了 migrate.py，
    不补跑的话改表结构的批次一上线就整站 500。补跑的是"已有迁移文件"，
    不是让应用自己发明结构。
"""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_from_directory
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import get_config, sqlite_db_path
from app.extensions import csrf, db, login_manager
from app.utils.errors import BusinessError
from app.utils.response import CODE_HTTP_STATUS, build
from app.utils.timezone import ensure_shanghai_tz
from app.utils.urls import current_target


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:
    """SQLite 连接级 PRAGMA。

    schema.sql 第 8 行明确要求：外键默认不生效，应用每次连接数据库后必须
    执行 PRAGMA foreign_keys = ON。这里对所有引擎生效（SQLite 专用语法，
    当前项目只用 SQLite；换成别的库需要加判断）。
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA busy_timeout = 5000")
    finally:
        cursor.close()


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        instance_relative_config=False,
        template_folder="templates",
        static_folder="static",
    )
    config_class = get_config(config_name)
    app.config.from_object(config_class)
    if config_overrides:
        app.config.update(config_overrides)

    # 生产环境的硬性校验（密钥等）：不满足就启动失败，别带着默认密钥上线
    validate = getattr(config_class, "validate", None)
    if validate is not None:
        validate(app.config)

    # 上传目录：按日期分目录存放图片
    upload_root = Path(app.config["UPLOAD_FOLDER"])
    upload_root.mkdir(parents=True, exist_ok=True)

    _preflight(app)

    # 托管平台（Altare）没有 shell，Build command 必须留空，没人跑得了
    # database/migrate.py。改表结构的批次不等迁移跑完就上线，新代码一 SELECT
    # 新列就报 no such column，整站 500——所以启动时把待执行的迁移补上。
    # 只补跑编号大于 user_version 的迁移，不建表、不建库文件。
    from app.db_migrate import run_startup_migrations

    run_startup_migrations(app)

    # SRS 8.1：服务器时区 Asia/Shanghai。
    # 必须**强制**设、不能用 setdefault——托管平台的容器常常已经预设了
    # TZ=UTC，setdefault 不会覆盖它，进程就一直跑在 UTC 上，
    # 于是 SQLite 的 datetime('now','localtime')（schema.sql 里 39 个列默认值
    # 和 11 个触发器靠它写时间戳）比应用层写死的 +08 慢 8 小时，
    # 登录锁定、IP 限流、订单超时这些"拿库里时间戳跟当前时间比"的逻辑全部失灵。
    # 详见 app/utils/timezone.py。
    #
    # 位置很重要：必须在启动迁移**之后**。迁移 005 要按宿主机真实时区算出
    # 历史数据该拨多少小时，进程时区一旦被钉成 +08 就看不出宿主机在哪了
    # （宿主机时区跟"进程时区"是两回事，前者是容器的，后者是我们自己设的）。
    ensure_shanghai_tz()

    _init_extensions(app)
    _register_blueprints(app)
    _register_error_handlers(app)
    _register_template_helpers(app)
    _register_cli(app)

    return app


def _preflight(app: Flask) -> None:
    """启动自检：数据库文件和上传目录是否就位。

    只记日志、不抛异常——``flask init-db`` 这类命令要在库还不存在时也能跑起来。
    真要排查时用 ``flask check-db``：它会逐项打印检查结果和修复命令。

    这里最常见的两类线上事故：
      * ``instance/`` 没建、库文件没初始化（instance/ 在 .gitignore 里，
        clone/pull 不会带过去）；
      * 文件属主和运行服务的用户不一致，SQLite 打不开。
    """
    from app.utils.db_health import check_sqlite_health

    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    db_path = sqlite_db_path(uri)
    if db_path is not None:
        health = check_sqlite_health(db_path)
        if not health.ok:
            app.logger.error("数据库不可用：%s", db_path)
            for ok, text in health.items:
                app.logger.error("  [%s] %s", "OK" if ok else "!!", text)

    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    if not os.access(upload_dir, os.W_OK):
        app.logger.error(
            "上传目录不可写：%s（图片上传会失败）", upload_dir
        )


def _init_extensions(app: Flask) -> None:
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        from app.models import User

        try:
            key = int(user_id)
        except (TypeError, ValueError):
            return None
        return db.session.get(User, key)

    @login_manager.unauthorized_handler
    def unauthorized():
        """未登录访问受保护页面：跳登录页并带上来源地址，登录后跳回。

        后台走独立登录入口（FR-K01 / Q14），不跟普通用户共用登录页。
        """
        if request.path.startswith("/api/"):
            return jsonify(build(40101, "请先登录")), 401
        from flask import redirect, url_for

        if request.path.startswith("/admin"):
            return redirect(url_for("admin.login", next=current_target()))
        return redirect(url_for("auth.login", next=current_target()))


def _register_blueprints(app: Flask) -> None:
    from app.blueprints.admin.routes import admin_bp
    from app.blueprints.api.routes import api_bp
    from app.blueprints.auth.routes import auth_bp
    from app.blueprints.goods.routes import goods_bp
    from app.blueprints.main.routes import main_bp
    from app.blueprints.orders.routes import orders_bp
    from app.blueprints.search.routes import search_bp
    from app.blueprints.services.routes import services_bp
    from app.blueprints.tasks.routes import tasks_bp
    from app.blueprints.uploads.routes import uploads_bp
    from app.blueprints.users.routes import users_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(uploads_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(services_bp)
    app.register_blueprint(goods_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(orders_bp)

    @app.before_request
    def enforce_session_lifetime():
        """FR-A04：会话滑动过期 + 绝对上限，超时强制登出。"""
        from app.services import session_service

        session_service.enforce_lifetime()

    @app.before_request
    def enforce_account_status():
        """4.5：封禁用户的会话立即失效。"""
        from app.services import session_service

        session_service.enforce_account_status()

    @app.before_request
    def force_admin_password_change():
        """FR-K01：种子管理员首次登录强制修改密码。"""
        from flask import redirect, url_for
        from flask_login import current_user

        from app.services import session_service

        if not current_user.is_authenticated:
            return None
        if not session_service.is_password_change_required():
            return None

        allowed = {
            "users.profile",
            "users.change_password",
            "auth.logout",
            "static",
        }
        if request.endpoint in allowed or request.endpoint is None:
            return None
        return redirect(url_for("users.profile"))

    @app.route("/uploads/<path:filename>")
    def uploaded_file(filename: str):
        """上传目录的静态访问。生产环境建议交给 Nginx 直接提供。"""
        return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(BusinessError)
    def handle_business_error(exc: BusinessError):
        if request.path.startswith("/api/"):
            return (
                jsonify(build(exc.code, exc.message, exc.data)),
                CODE_HTTP_STATUS.get(exc.code, 400),
            )
        return (
            render_template("errors/error.html", code=exc.code, message=exc.message),
            CODE_HTTP_STATUS.get(exc.code, 400),
        )

    @app.errorhandler(403)
    def handle_403(exc):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def handle_404(exc):
        if request.path.startswith("/api/"):
            return jsonify(build(40401, "内容不存在或已被删除")), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def handle_413(exc):
        message = "上传文件过大"
        if request.path.startswith("/api/"):
            return jsonify(build(40001, message)), 400
        return render_template("errors/error.html", code=40001, message=message), 400

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(exc):
        """唯一约束冲突 -> 409。

        并发下单/接单时，数据库的部分唯一索引会让“慢的那一方”撞约束
        （TC-06、TC-07）。这属于业务上的状态冲突，不是服务器错误，
        所以返回 409 而不是 500。
        """
        db.session.rollback()
        message = "该操作与当前数据状态冲突，请刷新后重试"
        if request.path.startswith("/api/"):
            return jsonify(build(40901, message)), 409
        return render_template("errors/error.html", code=40901, message=message), 409

    @app.errorhandler(OperationalError)
    def handle_db_operational_error(exc):
        """数据库打不开：库文件缺失、路径不对、权限不足、磁盘满。

        这几种在 SQLite 里是同一句 `unable to open database file`，
        光看这句分不出是哪一种。所以原始异常只进日志，页面给一句人话，
        排查步骤用 `flask check-db` 打印——FR-L05 要求错误页不泄露堆栈/SQL/路径。
        """
        try:
            db.session.rollback()
        except Exception:  # pragma: no cover - 回滚失败不能盖住原始错误
            pass
        app.logger.exception("数据库不可用：%s", exc)
        message = "数据库暂时不可用，请稍后再试。若持续出现，请检查服务器上的数据库初始化与权限。"
        if request.path.startswith("/api/"):
            return jsonify(build(50001, message)), 500
        return (
            render_template("errors/error.html", code=50001, message=message),
            500,
        )

    @app.errorhandler(500)
    def handle_500(exc):  # pragma: no cover - 依赖真实异常
        db.session.rollback()
        # FR-L05：错误页不泄露堆栈、SQL、路径
        if request.path.startswith("/api/"):
            return jsonify(build(50001, "系统开小差了，请稍后再试")), 500
        return render_template("errors/500.html"), 500


def _register_template_helpers(app: Flask) -> None:
    import re

    from markupsafe import Markup, escape

    from app.models import now
    from app.utils.money import cents_to_yuan

    @app.template_filter("yuan")
    def yuan_filter(value) -> str:
        """分 -> 元字符串。"""
        return cents_to_yuan(value)

    @app.template_filter("yuan_short")
    def yuan_short_filter(value) -> str:
        """分 -> 元，整数不带小数（SRS 9.4：价格展示 ¥30）。"""
        text = cents_to_yuan(value)
        return text[:-3] if text.endswith(".00") else text

    @app.template_filter("dt")
    def datetime_filter(value, fmt: str = "%Y-%m-%d %H:%M") -> str:
        """datetime -> 友好时间。"""
        if value is None:
            return ""
        return value.strftime(fmt)

    @app.template_filter("thumbnail")
    def thumbnail_filter(value) -> str:
        """原图地址 -> 缩略图地址。

        images 表只存原图地址，缩略图是同目录下的 thumb_ 前缀文件（见
        app/services/upload_service.py），所以按同样的规则推出来。
        """
        from app.services.upload_service import thumbnail_url

        return thumbnail_url(value or "")

    @app.template_filter("highlight")
    def highlight_filter(text, keyword) -> Markup:
        """把关键词高亮出来（FR-I01）。

        先转义再匹配，命中的部分包 <mark>——
        绝不能把用户输入原样塞进 HTML（TC-11 的 XSS 用例）。
        """
        if not text:
            return Markup("")
        escaped = str(escape(text))
        if not keyword:
            return Markup(escaped)
        needle = str(escape(keyword))
        if not needle:
            return Markup(escaped)
        pattern = re.compile(re.escape(needle), re.IGNORECASE)
        return Markup(pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", escaped))

    @app.context_processor
    def inject_globals():
        from app.models import SystemSetting

        site_name = "校园帮"
        if db.session is not None:
            try:
                row = db.session.get(SystemSetting, "site_name")
                if row and row.value:
                    site_name = row.value
            except Exception:  # pragma: no cover - 数据库不可用时不阻塞渲染
                pass
        return {
            "site_name": site_name,
            "server_now": now(),
            "current_year": now().year,
            # 登录后跳回当前页时用（别再用 request.full_path，它末尾恒带 "?"）
            "current_target": current_target,
        }


def _register_cli(app: Flask) -> None:
    @app.cli.command("check-settings")
    def check_settings() -> None:
        """打印当前系统设置。"""
        from app.utils.settings import all_settings

        for key, value in sorted(all_settings().items()):
            click_echo(f"{key} = {value}")

    @app.cli.command("init-db")
    def init_db() -> None:
        """建库（转调 database/init_db.py）。"""
        import subprocess
        import sys
        from pathlib import Path as _Path

        script = _Path(__file__).resolve().parent.parent / "database" / "init_db.py"
        cmd = [sys.executable, str(script)]
        # 建到应用真正连的那个库上，别建到另一个路径去
        db_path = sqlite_db_path(app.config["SQLALCHEMY_DATABASE_URI"])
        if db_path is not None:
            cmd += ["--db", str(db_path)]
        result = subprocess.run(cmd, check=False)
        raise SystemExit(result.returncode)

    @app.cli.command("check-db")
    def check_db() -> None:
        """检查数据库是否就位：文件在不在、权限对不对、能不能连上。

        服务器上遇到 `unable to open database file` 时先跑这个，
        它会逐项打印结论和对应的修复命令。
        """
        from app.utils.db_health import check_sqlite_health

        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        db_path = sqlite_db_path(uri)
        if db_path is None:
            click_echo(f"当前不是 SQLite 文件库（{uri}），跳过检查。")
            return
        health = check_sqlite_health(db_path)
        click_echo(health.render())
        if not health.ok:
            raise SystemExit(1)


def click_echo(message: str) -> None:
    # Flask 3.x 的 flask.cli 里没有 echo，用 click 自己的
    import click

    click.echo(message)
