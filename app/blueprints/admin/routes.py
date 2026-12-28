"""管理后台路由（FR-K01—FR-K09）。

权限：
  * 后台全部路由挂 staff_required；按 Q15 本期只有 admin 能进，
    auditor/support 是 P2 预留（要放开时把 staff_required 换成 admin_required 的补集即可）。
  * 普通用户访问后台返回 403（FR-K01）。
  * 每次敏感操作都写 audit_logs（BR-13）。
"""

from __future__ import annotations

from flask import (
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.blueprints.admin import admin_bp
from app.extensions import db
from app.forms import error_text
from app.models import (
    Announcement,
    AuditLog,
    Campus,
    Category,
    Goods,
    Report,
    SensitiveWord,
    Service,
    SystemSetting,
    Task,
    User,
)
from app.services import (
    admin_stats_service,
    admin_user_service,
    catalog_service,
    credit_service,
    moderation_service,
    notify_service,
    report_service,
)
from app.services.audit_service import log_admin_action
from app.services.content_service import ContentFilters
from app.utils.errors import PermissionDenied, StateConflict, ValidationError
from app.utils.pagination import paginate, read_page_args
from app.utils.permissions import admin_required
from app.utils.settings import invalidate_settings_cache

from app.forms.admin_forms import (
    AnnouncementForm,
    CampusForm,
    CategoryForm,
    CreditForm,
    RejectForm,
    ResetPasswordForm,
    SensitiveWordForm,
    SettingsForm,
    UserStatusForm,
)

# ------------------------------------------------------------
# 后台首页：数据看板（FR-K02）
# ------------------------------------------------------------
@admin_bp.route("/")
@admin_required
def dashboard():
    """后台看板。"""
    return render_template(
        "admin/dashboard.html",
        overview=admin_stats_service.overview(),
        pending=admin_stats_service.pending_breakdown(),
        user_trend=admin_stats_service.user_trend(),
        order_trend=admin_stats_service.order_trend(),
        distribution=admin_stats_service.category_distribution(),
        recent_logs=admin_user_service.recent_audit_logs(8),
        biz_labels=BIZ_LABELS,
    )


# ------------------------------------------------------------
# 内容审核与内容管理（FR-K01、FR-K04）
# ------------------------------------------------------------
CONTENT_VIEWS = {
    "service": ("技能服务", Service, "services.detail", "service_id"),
    "goods": ("二手商品", Goods, "goods.detail", "goods_id"),
    "task": ("悬赏任务", Task, "tasks.detail", "task_id"),
}

# 内容管理页支持的状态筛选
CONTENT_STATUS_FILTERS = {
    "service": [
        ("pending", "待审核"), ("online", "已上架"), ("offline", "已下架"),
        ("rejected", "已驳回"), ("deleted", "已删除"),
    ],
    "goods": [
        ("pending", "待审核"), ("on_sale", "在售"), ("reserved", "已预订"),
        ("sold", "已售出"), ("offline", "已下架"), ("rejected", "已驳回"),
        ("deleted", "已删除"),
    ],
    "task": [
        ("pending", "待审核"), ("open", "待接单"), ("taken", "进行中"),
        ("submitted", "待确认"), ("completed", "已完成"), ("cancelled", "已取消"),
        ("expired", "已过期"), ("rejected", "已驳回"),
    ],
}

STATUS_LABELS = {
    status: label
    for pairs in CONTENT_STATUS_FILTERS.values()
    for status, label in pairs
}

BIZ_LABELS = {"service": "技能服务", "goods": "二手商品", "task": "悬赏任务"}


def _pending_queue(biz_type: str, page: int, page_size: int):
    """待审核队列。先到先审，所以按提交时间正序。"""
    model = CONTENT_VIEWS[biz_type][1]
    stmt = (
        db.select(model)
        .where(model.status == "pending")
        .order_by(model.created_at.asc(), model.id.asc())
    )
    return paginate(stmt, page=page, page_size=page_size)


@admin_bp.route("/audits")
@admin_required
def audits():
    """待审核队列。可按业务类型过滤。"""
    from app.models import Image

    biz_type = (request.args.get("type") or "service").strip()
    if biz_type not in CONTENT_VIEWS:
        biz_type = "service"

    page, page_size = read_page_args(default_size=15)
    page_obj = _pending_queue(biz_type, page, page_size)

    # 每条内容的图片与举报次数
    images = {}
    report_counts = {}
    for item in page_obj.items:
        images[item.id] = (
            db.session.query(Image)
            .filter(Image.target_type == biz_type, Image.target_id == item.id)
            .order_by(Image.sort_order)
            .all()
        )
        report_counts[item.id] = (
            db.session.query(Report)
            .filter(Report.target_type == biz_type, Report.target_id == item.id)
            .count()
        )

    return render_template(
        "admin/audits.html",
        pending=admin_stats_service.pending_breakdown(),
        biz_type=biz_type,
        page=page_obj,
        images=images,
        report_counts=report_counts,
        status_labels=STATUS_LABELS,
        biz_labels=BIZ_LABELS,
    )


@admin_bp.route("/contents")
@admin_required
def contents():
    """内容管理：统一管理三类内容，按状态筛选（FR-K04）。"""
    biz_type = (request.args.get("type") or "service").strip()
    if biz_type not in CONTENT_VIEWS:
        biz_type = "service"

    model = CONTENT_VIEWS[biz_type][1]
    status = (request.args.get("status") or "").strip()
    keyword = (request.args.get("q") or "").strip()

    stmt = db.select(model)
    if status:
        stmt = stmt.where(model.status == status)
    if keyword:
        from app.services.content_service import escape_like

        stmt = stmt.where(model.title.like(f"%{escape_like(keyword)}%", escape="\\"))
    stmt = stmt.order_by(model.created_at.desc())

    page, page_size = read_page_args(default_size=15)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    return render_template(
        "admin/contents.html",
        biz_type=biz_type,
        status=status,
        keyword=keyword,
        page=page_obj,
        status_filters=CONTENT_STATUS_FILTERS[biz_type],
        status_labels=STATUS_LABELS,
        biz_labels=BIZ_LABELS,
    )


@admin_bp.route("/audits/<biz_type>/<int:content_id>/<action>", methods=["POST"])
@admin_required
def audit_action(biz_type: str, content_id: int, action: str):
    """审核动作：approve / reject / offline / restore / delete。

    状态由服务端决定，客户端只能选动作（BR-15）。
    """
    reason = (request.form.get("reason") or "").strip()

    try:
        if action == "approve":
            moderation_service.approve(biz_type, content_id, current_user.id, reason or None)
            flash("已通过审核", "success")
        elif action == "reject":
            moderation_service.reject(biz_type, content_id, current_user.id, reason)
            flash("已驳回并通知发布者", "success")
        elif action == "offline":
            moderation_service.force_offline(biz_type, content_id, current_user.id, reason)
            flash("已强制下架", "success")
        elif action == "restore":
            moderation_service.restore(biz_type, content_id, current_user.id, reason or None)
            flash("已恢复上架", "success")
        elif action == "delete":
            moderation_service.delete_content(biz_type, content_id, current_user.id, reason)
            flash("已删除", "success")
        else:
            raise ValidationError("未知的审核动作")
    except (ValidationError, PermissionDenied, StateConflict) as exc:
        flash(exc.message, "error")
        return redirect(request.referrer or url_for("admin.audits"))

    return redirect(request.referrer or url_for("admin.audits"))


# ------------------------------------------------------------
# 用户管理（FR-K03）
# ------------------------------------------------------------
@admin_bp.route("/users")
@admin_required
def users():
    """用户列表：按学号/昵称搜索。"""
    keyword = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    role = (request.args.get("role") or "").strip()

    stmt = admin_user_service.search_users(keyword or None, status or None, role or None)
    page, page_size = read_page_args(default_size=15)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    return render_template(
        "admin/users.html",
        page=page_obj,
        keyword=keyword,
        status=status,
        role=role,
        status_labels=admin_user_service.STATUS_LABELS,
    )


@admin_bp.route("/users/<int:user_id>")
@admin_required
def user_detail(user_id: int):
    """用户详情：资料、信用、发布、订单、举报记录。"""
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    return render_template(
        "admin/user_detail.html",
        user=user,
        overview=admin_user_service.user_overview(user),
        status_form=UserStatusForm(),
        credit_form=CreditForm(),
        reset_form=ResetPasswordForm(),
        status_labels=admin_user_service.STATUS_LABELS,
        credit_level=credit_service.credit_level,
    )


@admin_bp.route("/users/<int:user_id>/status", methods=["POST"])
@admin_required
def user_status(user_id: int):
    """禁言／封禁／解封（FR-A09）。"""
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    form = UserStatusForm()
    if not form.validate_on_submit():
        # 把表单自己写的提示带出来（"必须填写操作原因""原因长度为 2—500 字"），
        # 别用一句"请检查填写内容"把具体原因吃掉
        flash(error_text(form), "error")
        return redirect(url_for("admin.user_detail", user_id=user_id))

    try:
        admin_user_service.set_user_status(
            user, form.status.data, current_user.id, form.reason.data
        )
    except (ValidationError, PermissionDenied) as exc:
        flash(exc.message, "error")
        return redirect(url_for("admin.user_detail", user_id=user_id))

    flash("账号状态已更新", "success")
    return redirect(url_for("admin.user_detail", user_id=user_id))


@admin_bp.route("/users/<int:user_id>/credit", methods=["POST"])
@admin_required
def user_credit(user_id: int):
    """调整信用分（FR-K03）。"""
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    form = CreditForm()
    if not form.validate_on_submit():
        flash(error_text(form), "error")
        return redirect(url_for("admin.user_detail", user_id=user_id))

    try:
        admin_user_service.adjust_credit(
            user, form.change.data, current_user.id, form.reason.data
        )
    except (ValidationError, PermissionDenied) as exc:
        flash(exc.message, "error")
        return redirect(url_for("admin.user_detail", user_id=user_id))

    flash(f"信用分已调整为 {user.credit_score}", "success")
    return redirect(url_for("admin.user_detail", user_id=user_id))


@admin_bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@admin_required
def user_reset_password(user_id: int):
    """重置密码（FR-K03）。没有邮件服务，生成临时密码由管理员转达。"""
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    form = ResetPasswordForm()
    if not form.validate_on_submit():
        flash(error_text(form), "error")
        return redirect(url_for("admin.user_detail", user_id=user_id))

    temporary = admin_user_service.reset_password(user, current_user.id, form.reason.data)
    flash(f"临时密码：{temporary}（请当面或站内私信告知用户，并提醒尽快修改）", "warning")
    return redirect(url_for("admin.user_detail", user_id=user_id))


# ------------------------------------------------------------
# 举报管理（FR-K06）——举报功能在第 10 步，这里先给可用的处理页
# ------------------------------------------------------------
@admin_bp.route("/reports")
@admin_required
def reports():
    """举报列表。"""
    status = (request.args.get("status") or "pending").strip()
    stmt = db.select(Report)
    if status:
        stmt = stmt.where(Report.status == status)
    stmt = stmt.order_by(Report.created_at.desc())

    page, page_size = read_page_args(default_size=15)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    return render_template(
        "admin/reports.html",
        page=page_obj,
        status=status,
        reporter_names=_user_names([row.reporter_id for row in page_obj.items]),
        handler_names=_user_names(
            [row.handler_id for row in page_obj.items if row.handler_id]
        ),
    )


def _user_names(ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = db.session.query(User.id, User.nickname).filter(User.id.in_(ids)).all()
    return {row.id: row.nickname for row in rows}


@admin_bp.route("/reports/<int:report_id>/handle", methods=["POST"])
@admin_required
def report_handle(report_id: int):
    """处理举报（FR-K06）。"""
    report = db.session.get(Report, report_id)
    if report is None:
        abort(404)

    action = (request.form.get("action") or "").strip()
    note = (request.form.get("note") or "").strip()
    try:
        report_service.handle(report, action, current_user.id, note)
    except (ValidationError, PermissionDenied) as exc:
        flash(exc.message, "error")
        return redirect(url_for("admin.reports"))

    flash("举报已处理", "success")
    return redirect(url_for("admin.reports"))


# ------------------------------------------------------------
# 分类管理（FR-K05）
# ------------------------------------------------------------
@admin_bp.route("/categories", methods=["GET", "POST"])
@admin_required
def categories():
    """分类管理。已被使用的分类不可删除，只能停用。"""
    form = CategoryForm()
    if form.validate_on_submit():
        existing = (
            db.session.query(Category)
            .filter(Category.biz_type == form.biz_type.data, Category.name == form.name.data)
            .first()
        )
        if existing:
            flash("同一业务下分类名称不能重复", "error")
        else:
            row = Category(
                name=form.name.data.strip(),
                biz_type=form.biz_type.data,
                icon=(form.icon.data or "").strip() or None,
                sort_order=form.sort_order.data or 0,
                is_enabled=1 if form.is_enabled.data else 0,
            )
            db.session.add(row)
            db.session.flush()
            log_admin_action(
                current_user.id, "category_create", "category", row.id,
                {"name": row.name, "biz_type": row.biz_type},
            )
            db.session.commit()
            flash("分类已创建", "success")
        return redirect(url_for("admin.categories"))

    return render_template(
        "admin/categories.html",
        items=_catalog_rows(Category),
        form=form,
        usage=_category_usage(),
    )


def _catalog_rows(model):
    """分类按业务类型再按排序；校区没有 biz_type，只按排序。"""
    stmt = db.select(model)
    if hasattr(model, "biz_type"):
        stmt = stmt.order_by(model.biz_type.asc(), model.sort_order.asc(), model.id.asc())
    else:
        stmt = stmt.order_by(model.sort_order.asc(), model.id.asc())
    return list(db.session.execute(stmt).scalars().all())


def _category_usage() -> dict[int, int]:
    """每个分类被多少条内容使用。"""
    from sqlalchemy import func

    usage: dict[int, int] = {}
    for model in (Service, Goods, Task):
        rows = db.session.execute(
            db.select(model.category_id, func.count()).group_by(model.category_id)
        ).all()
        for category_id, count in rows:
            usage[category_id] = usage.get(category_id, 0) + int(count)
    return usage


@admin_bp.route("/categories/<int:category_id>/toggle", methods=["POST"])
@admin_required
def category_toggle(category_id: int):
    """启用 / 停用分类。已被使用的分类只能停用，不能删除（FR-K05）。"""
    row = db.session.get(Category, category_id)
    if row is None:
        abort(404)

    row.is_enabled = 0 if row.is_enabled else 1
    log_admin_action(
        current_user.id, "category_toggle", "category", row.id,
        {"is_enabled": row.is_enabled},
    )
    db.session.commit()
    flash("已停用" if not row.is_enabled else "已启用", "success")
    return redirect(url_for("admin.categories"))


@admin_bp.route("/categories/<int:category_id>/delete", methods=["POST"])
@admin_required
def category_delete(category_id: int):
    """删除分类。已被使用的一律拒绝——只能停用。"""
    row = db.session.get(Category, category_id)
    if row is None:
        abort(404)

    if _category_usage().get(category_id, 0) > 0:
        flash("该分类已被内容使用，不能删除，请改为停用", "error")
        return redirect(url_for("admin.categories"))

    db.session.delete(row)
    log_admin_action(current_user.id, "category_delete", "category", category_id,
                     {"name": row.name})
    db.session.commit()
    flash("分类已删除", "success")
    return redirect(url_for("admin.categories"))


# ------------------------------------------------------------
# 校区管理
# ------------------------------------------------------------
@admin_bp.route("/campuses", methods=["GET", "POST"])
@admin_required
def campuses():
    """校区管理。被引用的校区不可删除，只能停用（SRS 7.3）。"""
    form = CampusForm()
    if form.validate_on_submit():
        existing = (
            db.session.query(Campus).filter(Campus.name == form.name.data.strip()).first()
        )
        if existing:
            flash("校区名称不能重复", "error")
        else:
            row = Campus(
                name=form.name.data.strip(),
                sort_order=form.sort_order.data or 0,
                is_enabled=1 if form.is_enabled.data else 0,
            )
            db.session.add(row)
            db.session.flush()
            log_admin_action(
                current_user.id, "campus_create", "campus", row.id, {"name": row.name}
            )
            db.session.commit()
            flash("校区已创建", "success")
        return redirect(url_for("admin.campuses"))

    return render_template(
        "admin/campuses.html",
        items=_catalog_rows(Campus),
        form=form,
        usage=_campus_usage(),
    )


def _campus_usage() -> dict[int, int]:
    from sqlalchemy import func

    usage: dict[int, int] = {}
    for model in (Service, Goods, Task):
        rows = db.session.execute(
            db.select(model.campus_id, func.count())
            .where(model.campus_id.is_not(None))
            .group_by(model.campus_id)
        ).all()
        for campus_id, count in rows:
            usage[campus_id] = usage.get(campus_id, 0) + int(count)
    return usage


@admin_bp.route("/campuses/<int:campus_id>/toggle", methods=["POST"])
@admin_required
def campus_toggle(campus_id: int):
    row = db.session.get(Campus, campus_id)
    if row is None:
        abort(404)
    row.is_enabled = 0 if row.is_enabled else 1
    log_admin_action(current_user.id, "campus_toggle", "campus", row.id,
                     {"is_enabled": row.is_enabled})
    db.session.commit()
    flash("已停用" if not row.is_enabled else "已启用", "success")
    return redirect(url_for("admin.campuses"))


@admin_bp.route("/campuses/<int:campus_id>/delete", methods=["POST"])
@admin_required
def campus_delete(campus_id: int):
    row = db.session.get(Campus, campus_id)
    if row is None:
        abort(404)
    if _campus_usage().get(campus_id, 0) > 0:
        flash("该校区已被内容使用，不能删除，请改为停用", "error")
        return redirect(url_for("admin.campuses"))

    db.session.delete(row)
    log_admin_action(current_user.id, "campus_delete", "campus", campus_id, {"name": row.name})
    db.session.commit()
    flash("校区已删除", "success")
    return redirect(url_for("admin.campuses"))


# ------------------------------------------------------------
# 敏感词管理（FR-J08）
# ------------------------------------------------------------
@admin_bp.route("/words", methods=["GET", "POST"])
@admin_required
def words():
    """敏感词库增删改查。变更后对新内容立即生效（服务层每次都读库）。"""
    form = SensitiveWordForm()
    if form.validate_on_submit():
        word = form.word.data.strip()
        existing = db.session.query(SensitiveWord).filter(SensitiveWord.word == word).first()
        if existing:
            flash("该词条已存在", "error")
        else:
            row = SensitiveWord(
                word=word,
                level=form.level.data,
                category=form.category.data,
                is_enabled=1 if form.is_enabled.data else 0,
                created_by=current_user.id,
            )
            db.session.add(row)
            db.session.flush()
            log_admin_action(current_user.id, "word_create", "sensitive_word", row.id,
                             {"word": word, "level": row.level})
            db.session.commit()
            flash("词条已添加，立即生效", "success")
        return redirect(url_for("admin.words"))

    keyword = (request.args.get("q") or "").strip()
    stmt = db.select(SensitiveWord)
    if keyword:
        stmt = stmt.where(SensitiveWord.word.like(f"%{keyword}%"))
    stmt = stmt.order_by(SensitiveWord.level.asc(), SensitiveWord.id.asc())

    page, page_size = read_page_args(default_size=20)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    return render_template("admin/words.html", page=page_obj, form=form, keyword=keyword)


@admin_bp.route("/words/<int:word_id>/toggle", methods=["POST"])
@admin_required
def word_toggle(word_id: int):
    row = db.session.get(SensitiveWord, word_id)
    if row is None:
        abort(404)
    row.is_enabled = 0 if row.is_enabled else 1
    log_admin_action(current_user.id, "word_toggle", "sensitive_word", row.id,
                     {"is_enabled": row.is_enabled})
    db.session.commit()
    flash("已停用" if not row.is_enabled else "已启用", "success")
    return redirect(url_for("admin.words"))


@admin_bp.route("/words/<int:word_id>/delete", methods=["POST"])
@admin_required
def word_delete(word_id: int):
    row = db.session.get(SensitiveWord, word_id)
    if row is None:
        abort(404)
    db.session.delete(row)
    log_admin_action(current_user.id, "word_delete", "sensitive_word", word_id,
                     {"word": row.word})
    db.session.commit()
    flash("词条已删除", "success")
    return redirect(url_for("admin.words"))


# ------------------------------------------------------------
# 公告管理（FR-K07）
# ------------------------------------------------------------
@admin_bp.route("/announcements", methods=["GET", "POST"])
@admin_required
def announcements():
    """公告管理。"""
    form = AnnouncementForm()
    if form.validate_on_submit():
        row = Announcement(
            admin_id=current_user.id,
            title=form.title.data.strip(),
            content=form.content.data.strip(),
            is_top=1 if form.is_top.data else 0,
            status="published",
        )
        from app.models.base import now

        row.published_at = now()
        db.session.add(row)
        db.session.flush()
        log_admin_action(current_user.id, "announcement_create", "announcement", row.id,
                         {"title": row.title})
        db.session.commit()
        flash("公告已发布", "success")
        return redirect(url_for("admin.announcements"))

    stmt = db.select(Announcement).order_by(
        Announcement.is_top.desc(), Announcement.created_at.desc()
    )
    page, page_size = read_page_args(default_size=15)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    return render_template("admin/announcements.html", page=page_obj, form=form)


@admin_bp.route("/announcements/<int:announcement_id>/toggle", methods=["POST"])
@admin_required
def announcement_toggle(announcement_id: int):
    """上线 / 下线公告。"""
    from app.services.state_service import transition_announcement

    row = db.session.get(Announcement, announcement_id)
    if row is None:
        abort(404)

    target = "offline" if row.status == "published" else "published"
    transition_announcement(row, target)
    log_admin_action(current_user.id, f"announcement_{target}", "announcement", row.id)
    db.session.commit()
    flash("公告已下线" if target == "offline" else "公告已发布", "success")
    return redirect(url_for("admin.announcements"))


@admin_bp.route("/announcements/<int:announcement_id>/delete", methods=["POST"])
@admin_required
def announcement_delete(announcement_id: int):
    row = db.session.get(Announcement, announcement_id)
    if row is None:
        abort(404)
    db.session.delete(row)
    log_admin_action(current_user.id, "announcement_delete", "announcement", announcement_id,
                     {"title": row.title})
    db.session.commit()
    flash("公告已删除", "success")
    return redirect(url_for("admin.announcements"))


# ------------------------------------------------------------
# 操作日志（FR-K09）
# ------------------------------------------------------------
@admin_bp.route("/logs")
@admin_required
def logs():
    """操作日志，只读。支持按动作、操作人、目标筛选。"""
    action = (request.args.get("action") or "").strip()
    admin_id = (request.args.get("admin_id") or "").strip()
    target_type = (request.args.get("target_type") or "").strip()

    stmt = db.select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"%{action}%"))
    if admin_id.isdigit():
        stmt = stmt.where(AuditLog.admin_id == int(admin_id))
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type)
    stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())

    page, page_size = read_page_args(default_size=20)
    page_obj = paginate(stmt, page=page, page_size=page_size)

    actions = [
        row[0]
        for row in db.session.query(AuditLog.action).distinct().order_by(AuditLog.action).all()
    ]

    return render_template(
        "admin/logs.html",
        page=page_obj,
        action=action,
        admin_id=admin_id,
        target_type=target_type,
        actions=actions,
        admin_names=_user_names([row.admin_id for row in page_obj.items if row.admin_id]),
    )


# ------------------------------------------------------------
# 系统设置（FR-K08）
# ------------------------------------------------------------
# 可改的键与表单字段一一对应，代码里不硬编码业务值
SETTINGS_FIELDS = [
    ("site_name", "str"),
    ("audit_enabled", "bool"),
    ("allow_register", "bool"),
    ("announcement_enabled", "bool"),
    ("sensitive_filter_enabled", "bool"),
    ("page_size", "int"),
    ("max_daily_posts", "int"),
    ("min_credit", "int"),
    ("order_timeout_hours", "int"),
    ("evaluation_window_days", "int"),
    ("upload_max_mb", "int"),
    ("max_images_service", "int"),
    ("max_images_goods", "int"),
    ("max_images_task", "int"),
    ("contact_visibility", "str"),
]


@admin_bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    """系统设置。修改必须记录日志（FR-K08、BR-13）。"""
    form = SettingsForm()

    if form.validate_on_submit():
        before = {
            key: (db.session.get(SystemSetting, key).value if db.session.get(SystemSetting, key) else None)
            for key, _kind in SETTINGS_FIELDS
        }
        after = {}
        for key, kind in SETTINGS_FIELDS:
            raw = getattr(form, key).data
            if kind == "bool":
                value = "1" if raw else "0"
            else:
                value = str(raw)
            after[key] = value

            row = db.session.get(SystemSetting, key)
            if row is None:
                row = SystemSetting(key=key, value=value)
                db.session.add(row)
            else:
                row.value = value

        changed = {
            key: {"from": before[key], "to": after[key]}
            for key in after
            if before.get(key) != after[key]
        }
        if changed:
            log_admin_action(current_user.id, "settings_update", "system_setting", None, changed)
        db.session.commit()
        invalidate_settings_cache()
        flash("设置已保存" if changed else "没有需要保存的改动", "success")
        return redirect(url_for("admin.settings"))

    if request.method == "GET":
        for key, kind in SETTINGS_FIELDS:
            row = db.session.get(SystemSetting, key)
            if row is None:
                continue
            field = getattr(form, key)
            if kind == "bool":
                field.data = row.value == "1"
            elif kind == "int":
                field.data = int(row.value or 0)
            else:
                field.data = row.value

    return render_template(
        "admin/settings.html",
        form=form,
        all_settings={
            row.key: row.value
            for row in db.session.query(SystemSetting).order_by(SystemSetting.key).all()
        },
    )


# ------------------------------------------------------------
# 管理员登录入口（FR-K01）
# ------------------------------------------------------------
@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    """独立的管理员登录入口（Q14：与普通用户登录页分离，便于限制来源）。

    普通用户在这个入口登录会被拒绝，必须走 /auth/login。
    """
    from app.blueprints.auth.routes import _client_ip, _safe_next
    from app.forms.auth_forms import LoginForm
    from app.services import auth_service, session_service
    from app.utils.response import CODE_HTTP_STATUS

    if current_user.is_authenticated:
        return redirect(url_for("admin.dashboard") if current_user.is_admin
                        else url_for("main.index"))

    form = LoginForm()
    error = None
    status = 200

    if form.validate_on_submit():
        identifier = form.identifier.data.strip()
        ip = _client_ip()
        user_agent = request.headers.get("User-Agent", "")

        if auth_service.ip_rate_limited(ip):
            error, status = "操作太频繁，请稍后再试", 429
        elif auth_service.account_locked(identifier):
            minutes = max(auth_service.lock_remaining_seconds(identifier) // 60 + 1, 1)
            error, status = f"账号已锁定，请 {minutes} 分钟后再试", 429
        else:
            try:
                user = auth_service.authenticate(identifier, form.password.data)
            except auth_service.AuthFailed as exc:
                auth_service.record_attempt(identifier, ip, False, user_agent)
                error, status = str(exc), 401
            else:
                if not user.is_admin:
                    auth_service.record_attempt(identifier, ip, False, user_agent)
                    log_admin_action(user.id, "admin_login_denied", "user", user.id,
                                     {"reason": "非管理员从后台入口登录"})
                    db.session.commit()
                    error = "该账号不是管理员，请使用普通登录入口"
                    status = 403
                else:
                    auth_service.record_attempt(identifier, ip, True, user_agent)
                    auth_service.touch_login(user)
                    session_service.mark_login(user, remember=bool(form.remember.data))
                    log_admin_action(user.id, "admin_login", "user", user.id)
                    db.session.commit()

                    if auth_service.is_seed_password(form.password.data):
                        session_service.mark_password_change_required()
                        flash("首次登录请先修改初始密码", "warning")
                        return redirect(url_for("users.profile"))

                    flash("登录成功", "success")
                    return redirect(_safe_next(request.args.get("next")))

    return render_template("admin/login.html", form=form, error=error), status


@admin_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    """后台内的改密页，配合强制改密流程（FR-K01）。"""
    from app.forms.auth_forms import ChangePasswordForm
    from app.services import auth_service, session_service

    form = ChangePasswordForm()
    if form.validate_on_submit():
        try:
            auth_service.change_password(
                current_user, form.old_password.data, form.password.data
            )
        except ValidationError as exc:
            flash(exc.message, "error")
        else:
            session_service.clear_password_change_required()
            session_service.clear_login()
            flash("密码已修改，请使用新密码重新登录", "success")
            return redirect(url_for("admin.login"))

    return render_template("admin/change_password.html", form=form)
