"""应用配置。

分三层：BaseConfig（公共默认）→ DevelopmentConfig / TestingConfig / ProductionConfig。
环境变量由 .env 注入（python-dotenv），.env 不进 Git，.env.example 进 Git。
"""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"
UPLOAD_DIR = BASE_DIR / "uploads"

load_dotenv(BASE_DIR / ".env")

# .env.example 里的默认密钥；生产环境必须换掉
DEFAULT_SECRET_KEY = "dev-secret-please-change-me"


def _bool_env(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def resolve_db_url(raw: str | None) -> str:
    """把 DATABASE_URL 规整成 SQLAlchemy 能用的 URI。

    为什么要规整：SQLite 的**相对**路径是按进程工作目录解析的，不是按项目根目录。
    本地 `python run.py` 的工作目录恰好是项目根，看不出问题；服务器上用
    systemd / gunicorn 拉起时工作目录往往是 `/` 或用户家目录，于是库文件
    "找不到"，报 `sqlite3.OperationalError: unable to open database file`。
    所以这里把相对路径统一钉到项目根目录，让本地和服务器行为一致。

    认得三种写法：
      * sqlite:///<路径>       —— 标准 URI（相对路径按项目根解析）
      * sqlite:////<绝对路径>  —— 绝对路径
      * /绝对/路径 或 ./相对路径 —— 裸路径，自动当 SQLite 文件处理
    """
    value = (raw or "").strip()
    if not value:
        return f"sqlite:///{INSTANCE_DIR / 'campus.db'}"

    # 裸路径：没写协议就当 SQLite 文件
    if "://" not in value:
        value = f"sqlite:///{value}"

    url = make_url(value)
    if url.drivername != "sqlite" or not url.database:
        # 非 SQLite（未来换 MySQL/PostgreSQL）原样透传
        return value

    db_path = url.database
    if db_path == ":memory:" or db_path.startswith("file:"):
        # 内存库 / SQLAlchemy 的 file: URI，不能改写
        return value
    if Path(db_path).is_absolute():
        return value
    return url.set(database=str((BASE_DIR / db_path).resolve())).render_as_string(
        hide_password=False
    )


def sqlite_db_path(uri: str) -> Path | None:
    """从 URI 里取出 SQLite 的文件路径；不是 SQLite 文件库则返回 None。"""
    try:
        url = make_url(uri)
    except Exception:  # pragma: no cover - URI 非法时交给上层报错
        return None
    if url.drivername != "sqlite" or not url.database:
        return None
    if url.database == ":memory:" or url.database.startswith("file:"):
        return None
    return Path(url.database)


def resolve_upload_dir(raw: str | None) -> str:
    """上传目录同样要钉在项目根目录，否则服务器上会散落到工作目录里。"""
    value = (raw or "").strip()
    if not value:
        return str(UPLOAD_DIR)
    path = Path(value)
    if path.is_absolute():
        return str(path)
    return str((BASE_DIR / path).resolve())


class BaseConfig:
    """公共配置。"""

    # ---- 密钥 ----
    SECRET_KEY = os.environ.get("SECRET_KEY", DEFAULT_SECRET_KEY)

    # ---- 数据库 ----
    # schema.sql 是结构的唯一来源；应用只连接、不建表、不改表。
    SQLALCHEMY_DATABASE_URI = resolve_db_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"check_same_thread": False},
        "pool_pre_ping": True,
    }

    # ---- 会话（FR-A04）----
    # 普通会话 2 小时、记住我 7 天，均为滑动过期。
    # 滑动过期 + 绝对上限由 app/auth/session.py 实现（绝对上限存 session 内部）。
    PERMANENT_SESSION_LIFETIME = timedelta(hours=2)
    SESSION_REFRESH_EACH_REQUEST = True
    REMEMBER_ME_DURATION = timedelta(days=7)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = False

    # ---- CSRF ----
    # 注意：Flask-WTF 要的是**秒数**（int），不是 timedelta，写错会在校验时抛
    # TypeError 并返回 500。TestingConfig 会关掉 CSRF，所以要用 tests/test_csrf.py 守住。
    WTF_CSRF_TIME_LIMIT = 2 * 60 * 60

    # ---- 上传（BR-12 / 8.5）----
    UPLOAD_FOLDER = resolve_upload_dir(os.environ.get("UPLOAD_FOLDER"))
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024  # 全局硬上限，单张 5MB 由上传服务再校验
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
    ALLOWED_IMAGE_MIMETYPES = {
        "image/jpeg": {".jpg", ".jpeg"},
        "image/png": {".png"},
        "image/webp": {".webp"},
    }
    AVATAR_MAX_MB = 2
    IMAGE_MAX_MB = 5

    # ---- 分页（8.1）----
    PAGE_SIZE_DEFAULT = 12
    PAGE_SIZE_MAX = 50

    # ---- 其它 ----
    SITE_NAME = "校园帮"
    JSON_SORT_KEYS = False
    TEMPLATES_AUTO_RELOAD = False


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    TEMPLATES_AUTO_RELOAD = True
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


class TestingConfig(BaseConfig):
    TESTING = True
    DEBUG = False
    WTF_CSRF_ENABLED = False  # 测试里不阻塞表单提交
    SQLALCHEMY_DATABASE_URI = resolve_db_url(
        os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
    )
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"check_same_thread": False}}


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True

    # 生产环境必须显式设置 SECRET_KEY，否则启动即失败
    @classmethod
    def validate(cls, config: dict | None = None) -> None:
        # 注意：不能拿 cls.SECRET_KEY 和 BaseConfig.SECRET_KEY 比——子类是继承
        # 同一个属性，两者永远相等，那样这个校验就变成了"生产环境永远起不来"。
        # 要跟"没配环境变量时的默认值"比。
        secret = (config or {}).get("SECRET_KEY", cls.SECRET_KEY)
        if secret == DEFAULT_SECRET_KEY:
            raise RuntimeError(
                "生产环境必须通过环境变量 SECRET_KEY 配置密钥（当前仍是默认值）。\n"
                "生成一个：python -c \"import secrets; print(secrets.token_hex(32))\""
            )


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(name: str | None = None):
    """按名称取配置类；未指定时读 FLASK_ENV，再读 ALTARE_ENV，默认 development。

    ALTARE_ENV 是 Altare 平台自动注入的（线上=production，预览=preview），
    认它是为了在平台上不配 FLASK_ENV 也能进生产模式——
    否则会落到 development 配置：SECRET_KEY 用源码里的默认值（公开在仓库里）、
    Cookie 不带 Secure、出错时不是友好错误页。
    """
    key = (
        name
        or os.environ.get("FLASK_ENV")
        or os.environ.get("ALTARE_ENV")
        or "development"
    ).lower()
    return CONFIGS.get(key, DevelopmentConfig)
