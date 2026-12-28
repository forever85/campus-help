"""账号与认证（FR-A01 / A02 / A03 / A04 / A07 / A08 / A09）。"""

from __future__ import annotations

from datetime import timedelta

from app.extensions import db
from app.models import LoginAttempt, User
from app.models.base import now
from app.services import auth_service

# seed.sql 里已有 1 个管理员账号
BASE_USER_COUNT = 1


def _register(client, student_no="20240001", nickname="阿林", password="campus123",
              password2=None, agree=True, email=""):
    return client.post(
        "/auth/register",
        data={
            "student_no": student_no,
            "nickname": nickname,
            "email": email,
            "password": password,
            "password2": password2 if password2 is not None else password,
            "agree": "y" if agree else "",
        },
        follow_redirects=True,
    )


def _login(client, identifier="20240001", password="campus123", remember=False):
    return client.post(
        "/auth/login",
        data={
            "identifier": identifier,
            "password": password,
            "remember": "y" if remember else "",
        },
        follow_redirects=True,
    )


# ------------------------------------------------------------
# FR-A01 学号注册
# ------------------------------------------------------------
def test_register_success_and_auto_login(app, client):
    response = _register(client)
    assert response.status_code == 200
    assert "注册成功" in response.get_data(as_text=True)

    user = db.session.query(User).filter_by(student_no="20240001").one()
    assert user.nickname == "阿林"
    assert user.role == "user"
    assert user.status == "active"
    assert user.credit_score == 100
    assert user.password_hash != "campus123"      # 只存哈希
    assert user.password_hash.startswith("scrypt") or "pbkdf2" in user.password_hash


def test_register_duplicate_student_no(app, client):
    _register(client)
    client.post("/auth/logout")
    response = _register(client, nickname="第二个")
    assert "该学号已注册" in response.get_data(as_text=True)
    assert db.session.query(User).filter_by(student_no="20240001").count() == 1


def test_register_weak_password_rejected(app, client):
    response = _register(client, password="abcdefgh", password2="abcdefgh")
    assert "密码" in response.get_data(as_text=True)
    assert db.session.query(User).count() == BASE_USER_COUNT


def test_register_password_mismatch_rejected(app, client):
    response = _register(client, password="campus123", password2="campus124")
    assert "两次输入的密码不一致" in response.get_data(as_text=True)


def test_register_requires_agreement(app, client):
    """FR-A10：未勾选协议不可提交。"""
    response = _register(client, agree=False)
    assert "用户协议" in response.get_data(as_text=True)
    assert db.session.query(User).count() == BASE_USER_COUNT


def test_register_rejects_sensitive_nickname(app, client):
    """SRS 6.1：昵称含敏感词要提示修改。"""
    response = _register(client, nickname="代写代考")
    assert "不允许使用的词" in response.get_data(as_text=True)
    assert db.session.query(User).count() == BASE_USER_COUNT


def test_register_rejects_invalid_email(app, client):
    """FR-A01：邮箱是找回密码的依据，格式不对要当场拒掉。"""
    response = _register(client, email="invalid-email-xyz")
    assert "邮箱格式不正确" in response.get_data(as_text=True)
    assert db.session.query(User).count() == BASE_USER_COUNT


def test_register_accepts_valid_email(app, client):
    """合法邮箱正常注册，并统一转小写保存。"""
    response = _register(client, email="QaTest@Example.COM")
    assert "注册成功" in response.get_data(as_text=True)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    assert user.email == "qatest@example.com"


def test_register_blank_email_is_optional(app, client):
    """邮箱是可选的：留空、只打空格都不该报错。"""
    response = _register(client, email="   ")
    assert "注册成功" in response.get_data(as_text=True)
    user = db.session.query(User).filter_by(student_no="20240001").one()
    assert user.email is None


def test_register_rejects_short_student_no(app, client):
    response = _register(client, student_no="123")
    assert "学号" in response.get_data(as_text=True)


# ------------------------------------------------------------
# FR-A02 登录
# ------------------------------------------------------------
def test_login_with_student_no(app, client):
    _register(client)
    client.post("/auth/logout")
    response = _login(client)
    assert "登录成功" in response.get_data(as_text=True)


def test_login_with_email(app, client):
    client.post(
        "/auth/register",
        data={
            "student_no": "20240002",
            "nickname": "小周",
            "email": "zhou@campus.local",
            "password": "campus123",
            "password2": "campus123",
            "agree": "y",
        },
    )
    client.post("/auth/logout")
    response = _login(client, identifier="zhou@campus.local")
    assert "登录成功" in response.get_data(as_text=True)


def test_login_failure_message_is_generic(app, client):
    """FR-A02：失败提示统一为“账号或密码错误”，不暴露账号是否存在。"""
    _register(client)
    client.post("/auth/logout")

    response = _login(client, password="wrongpassword")
    wrong_password = response.get_data(as_text=True)
    response = _login(client, identifier="99999999")
    unknown_account = response.get_data(as_text=True)

    assert "账号或密码错误" in wrong_password
    assert "账号或密码错误" in unknown_account


def test_login_redirects_to_next(app, client):
    _register(client)
    client.post("/auth/logout")
    response = client.post(
        "/auth/login?next=/me",
        data={"identifier": "20240001", "password": "campus123"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/me")


def test_login_rejects_external_next(app, client):
    """开放重定向防护。"""
    _register(client)
    client.post("/auth/logout")
    response = client.post(
        "/auth/login?next=//evil.example.com",
        data={"identifier": "20240001", "password": "campus123"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "evil.example.com" not in response.headers["Location"]


# ------------------------------------------------------------
# FR-A03 退出
# ------------------------------------------------------------
def test_logout_clears_session(app, client):
    _register(client)
    response = client.post("/auth/logout", follow_redirects=True)
    assert "已退出登录" in response.get_data(as_text=True)

    response = client.get("/me", follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_login_required_redirects_to_login(app, client):
    response = client.get("/me", follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


# ------------------------------------------------------------
# FR-A08 登录安全
# ------------------------------------------------------------
def test_account_locked_after_five_failures(app, client):
    """同一账号连续 5 次失败后锁定 15 分钟。"""
    _register(client)
    client.post("/auth/logout")

    for _ in range(5):
        _login(client, password="wrongpassword")

    response = _login(client, password="campus123")
    assert "已锁定" in response.get_data(as_text=True)

    attempts = db.session.query(LoginAttempt).filter_by(identifier="20240001").all()
    assert len(attempts) == 5
    assert all(a.success == 0 for a in attempts)


def test_successful_login_resets_lock_counter(app, client):
    """一次成功登录不计入失败次数。"""
    _register(client)
    client.post("/auth/logout")
    for _ in range(4):
        _login(client, password="wrongpassword")
    _login(client)  # 成功
    client.post("/auth/logout")
    response = _login(client, password="wrongpassword")
    assert "账号或密码错误" in response.get_data(as_text=True)
    assert "已锁定" not in response.get_data(as_text=True)


def test_ip_rate_limit(app, client):
    """同一 IP 每分钟登录请求不超过 10 次。"""
    # 用不同账号，避免先触发账号锁定，只验证 IP 限流
    for index in range(10):
        client.post("/auth/login", data={"identifier": f"student{index}", "password": "y"})
    response = client.post("/auth/login", data={"identifier": "studentX", "password": "y"})
    assert response.status_code == 429
    assert "操作太频繁" in response.get_data(as_text=True)


def test_login_attempts_recorded_with_ip_and_agent(app, client):
    _register(client)
    client.post("/auth/logout")
    _login(client, password="wrongpassword")

    attempt = db.session.query(LoginAttempt).order_by(LoginAttempt.id.desc()).first()
    assert attempt.identifier == "20240001"
    assert attempt.success == 0
    assert attempt.ip
    assert attempt.user_agent is not None


# ------------------------------------------------------------
# FR-A09 账号状态
# ------------------------------------------------------------
def test_banned_user_cannot_login(app, client):
    _register(client)
    client.post("/auth/logout")
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.status = "banned"
    db.session.commit()

    response = _login(client)
    assert "封禁" in response.get_data(as_text=True)


def test_muted_user_can_login(app, client):
    _register(client)
    client.post("/auth/logout")
    user = db.session.query(User).filter_by(student_no="20240001").one()
    user.status = "muted"
    db.session.commit()

    response = _login(client)
    assert "登录成功" in response.get_data(as_text=True)
    assert user.is_active is True
    assert user.can_publish is False


# ------------------------------------------------------------
# FR-A04 会话
# ------------------------------------------------------------
def test_session_has_absolute_expiry(app, client):
    from app.services import session_service

    _register(client)
    with client.session_transaction() as sess:
        assert "auth_abs_exp" in sess
        assert "auth_sliding_ttl" in sess
        assert sess["auth_sliding_ttl"] == session_service.LOGIN_TTL


def test_remember_me_extends_window(app, client):
    from app.services import session_service

    _register(client)
    client.post("/auth/logout")
    _login(client, remember=True)
    with client.session_transaction() as sess:
        assert sess["auth_sliding_ttl"] == session_service.REMEMBER_TTL


def test_session_expires_and_forces_logout(app, client):
    """会话超过绝对上限后强制登出。"""
    _register(client)
    with client.session_transaction() as sess:
        sess["auth_abs_exp"] = int(now().timestamp()) - 1

    response = client.get("/me", follow_redirects=True)
    body = response.get_data(as_text=True)
    assert "登录已过期" in body


def test_session_sliding_extends_cookie_but_not_absolute_cap(app, client):
    """滑动续期不会突破绝对上限。"""
    from app.services import session_service

    _register(client)
    with client.session_transaction() as sess:
        original_abs = sess["auth_abs_exp"]
        sess["auth_abs_exp"] = int(now().timestamp()) + 5
        sess["auth_sliding_ttl"] = session_service.REMEMBER_TTL
        expected = sess["auth_abs_exp"]

    client.get("/")  # 触发续期
    with client.session_transaction() as sess:
        assert sess["auth_abs_exp"] == expected  # 绝对上限不变


# ------------------------------------------------------------
# FR-A07 修改密码
# ------------------------------------------------------------
def test_change_password(app, client):
    _register(client)
    response = client.post(
        "/me/password",
        data={
            "old_password": "campus123",
            "password": "newpass456",
            "password2": "newpass456",
        },
        follow_redirects=True,
    )
    assert "密码已修改" in response.get_data(as_text=True)

    # 改完要重新登录
    client.post("/auth/logout")
    assert "账号或密码错误" in _login(client, password="campus123").get_data(as_text=True)
    assert "登录成功" in _login(client, password="newpass456").get_data(as_text=True)


def test_change_password_requires_correct_old_password(app, client):
    _register(client)
    response = client.post(
        "/me/password",
        data={
            "old_password": "wrongold",
            "password": "newpass456",
            "password2": "newpass456",
        },
        follow_redirects=True,
    )
    assert "原密码不正确" in response.get_data(as_text=True)


# ------------------------------------------------------------
# 服务层
# ------------------------------------------------------------
def test_recent_failures_only_counts_last_15_minutes(app, client):
    _register(client)
    client.post("/auth/logout")
    for _ in range(3):
        _login(client, password="wrongpassword")

    # 把这三条记录挪到 20 分钟前
    old = now() - timedelta(minutes=20)
    for attempt in db.session.query(LoginAttempt).all():
        attempt.created_at = old
    db.session.commit()

    assert auth_service.recent_failures("20240001") == 0
    assert auth_service.account_locked("20240001") is False


def test_student_no_check_is_case_insensitive(app, client):
    _register(client, student_no="20240001")
    assert auth_service.student_no_exists("20240001") is True
    assert auth_service.student_no_exists("2024ABC1") is False


# ------------------------------------------------------------
# FR-A03 “记住我”令牌
# ------------------------------------------------------------
def test_logout_clears_remember_cookie(app, client):
    """FR-A03：退出要清掉“记住我”令牌，不能只清会话。"""
    _register(client)
    client.post("/auth/logout")
    _login(client, remember=True)

    assert client.get_cookie("remember_token") is not None

    client.post("/auth/logout")
    assert client.get_cookie("remember_token") is None


def test_expired_session_also_clears_remember_cookie(app, client):
    """会话到期时，“记住我”令牌也要一起失效，不能靠它绕过绝对上限。"""
    _register(client)
    client.post("/auth/logout")
    _login(client, remember=True)

    with client.session_transaction() as sess:
        sess["auth_abs_exp"] = int(now().timestamp()) - 1

    client.get("/me", follow_redirects=True)

    assert client.get_cookie("remember_token") is None

    # 之后再访问受保护页面仍然需要登录
    response = client.get("/me", follow_redirects=False)
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]
