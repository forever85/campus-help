"""应用配置。

分三层：BaseConfig（公共默认）→ DevelopmentConfig / TestingConfig / ProductionConfig。
环境变量由 .env 注入（python-dotenv），.env 不进 Git，.env.example 进 Git。
"""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"
UPLOAD_DIR = BASE_DIR / "uploads"

load_dotenv(BASE_DIR / ".env")


def _bool_env(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class BaseConfig:
    """公共配置。"""

    # ---- 密钥 ----
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-please-change-me")

    # ---- 数据库 ----
    # schema.sql 是结构的唯一来源；应用只连接、不建表、不改表。
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{INSTANCE_DIR / 'campus.db'}"
    )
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
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", str(UPLOAD_DIR))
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
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "TEST_DATABASE_URL", "sqlite:///:memory:"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"check_same_thread": False}}


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    # 生产环境必须显式设置 SECRET_KEY，否则启动即失败
    @classmethod
    def validate(cls) -> None:
        if cls.SECRET_KEY == BaseConfig.SECRET_KEY:
            raise RuntimeError("生产环境必须通过环境变量 SECRET_KEY 配置密钥")


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(name: str | None = None):
    """按名称取配置类；未指定时读 FLASK_ENV，默认 development。"""
    key = (name or os.environ.get("FLASK_ENV") or "development").lower()
    return CONFIGS.get(key, DevelopmentConfig)
