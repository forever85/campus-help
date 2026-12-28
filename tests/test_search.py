"""首页聚合、列表筛选与搜索（FR-I01—FR-I04、TC-09、TC-11）。"""

from __future__ import annotations

from app.extensions import db
from app.models import Category, Goods, Service, Task, User
from app.models.base import now
from app.services import auth_service


def _user(student_no: str, nickname: str) -> User:
    user = auth_service.register_user(student_no, nickname, "campus123")
    db.session.refresh(user)
    return user


def _category(biz_type: str, name: str) -> Category:
    row = db.session.query(Category).filter_by(biz_type=biz_type, name=name).one()
    return row


def _service(author: User, title: str, **kwargs) -> Service:
    row = Service(
        user_id=author.id,
        category_id=kwargs.pop("category_id", _category("service", "系统安装").id),
        title=title,
        description=kwargs.pop("description", "提供系统重装与软件安装服务，可现场验货。"),
        price_type=kwargs.pop("price_type", "fixed"),
        price_cents=kwargs.pop("price_cents", 3000),
        service_mode=kwargs.pop("service_mode", "offline"),
        campus_id=kwargs.pop("campus_id", None),
        location=kwargs.pop("location", "东区宿舍"),
        status=kwargs.pop("status", "online"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _goods(author: User, title: str, **kwargs) -> Goods:
    row = Goods(
        user_id=author.id,
        category_id=kwargs.pop("category_id", _category("goods", "数码电子").id),
        trade_type=kwargs.pop("trade_type", "sell"),
        title=title,
        description=kwargs.pop("description", "九成新，校内自提，可现场验货。"),
        price_cents=kwargs.pop("price_cents", 48000),
        condition=kwargs.pop("condition", "like_new"),
        trade_method=kwargs.pop("trade_method", "pickup"),
        campus_id=kwargs.pop("campus_id", None),
        location=kwargs.pop("location", "东区"),
        status=kwargs.pop("status", "on_sale"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _task(author: User, title: str, **kwargs) -> Task:
    from datetime import timedelta

    row = Task(
        publisher_id=author.id,
        category_id=kwargs.pop("category_id", _category("task", "跑腿代办").id),
        title=title,
        description=kwargs.pop("description", "帮忙到菜鸟驿站取两个快递，送到宿舍楼下。"),
        finish_standard=kwargs.pop("finish_standard", "送到宿舍楼下并拍照确认。"),
        reward_type=kwargs.pop("reward_type", "cash"),
        reward_cents=kwargs.pop("reward_cents", 500),
        deadline=kwargs.pop("deadline", now() + timedelta(days=1)),
        campus_id=kwargs.pop("campus_id", None),
        location=kwargs.pop("location", "西区"),
        status=kwargs.pop("status", "open"),
        **kwargs,
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# FR-I04 首页聚合
# ------------------------------------------------------------
def test_homepage_shows_aggregation(app, client):
    author = _user("20240001", "阿林")
    _service(author, "Windows 11 重装与软件安装")
    _goods(author, "27 寸 2K 显示器")
    _task(author, "代取快递")

    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Windows 11 重装与软件安装" in body
    assert "27 寸 2K 显示器" in body
    assert "代取快递" in body
    # 公告与分类入口
    assert "欢迎使用校园帮" in body
    assert "系统安装" in body
    # 平台数据
    assert "注册用户" in body


def test_homepage_visible_to_guests(app, client):
    """FR-I04：未登录可浏览。"""
    assert client.get("/").status_code == 200


def test_homepage_only_shows_visible_content(app, client):
    author = _user("20240001", "阿林")
    _service(author, "待审核的服务", status="pending")
    _service(author, "已下架的服务", status="offline")
    _goods(author, "已售出的商品", status="sold")

    body = client.get("/").get_data(as_text=True)
    assert "待审核的服务" not in body
    assert "已下架的服务" not in body
    assert "已售出的商品" not in body


# ------------------------------------------------------------
# 列表页
# ------------------------------------------------------------
def test_service_list(app, client):
    author = _user("20240001", "阿林")
    _service(author, "装系统服务", price_cents=3000)
    _service(author, "修电脑服务", price_cents=10000)

    response = client.get("/services")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "装系统服务" in body
    assert "修电脑服务" in body


def test_service_list_filter_by_category(app, client):
    author = _user("20240001", "阿林")
    _service(author, "装系统服务")
    _service(
        author,
        "辅导服务",
        category_id=_category("service", "学习辅导").id,
    )

    body = client.get(
        f"/services?category_id={_category('service', '学习辅导').id}"
    ).get_data(as_text=True)
    assert "辅导服务" in body
    assert "装系统服务" not in body


def test_service_list_filter_by_price_range(app, client):
    author = _user("20240001", "阿林")
    _service(author, "便宜服务", price_cents=3000)
    _service(author, "贵服务", price_cents=100000)

    # 价格筛选用的是“元”，¥1000 = 100000 分
    body = client.get("/services?min_price=500&max_price=2000").get_data(as_text=True)
    assert "贵服务" in body
    assert "便宜服务" not in body


def test_service_list_sort_by_price(app, client):
    author = _user("20240001", "阿林")
    _service(author, "便宜服务", price_cents=3000)
    _service(author, "贵服务", price_cents=100000)

    body = client.get("/services?sort=price_asc").get_data(as_text=True)
    assert body.index("便宜服务") < body.index("贵服务")

    body = client.get("/services?sort=price_desc").get_data(as_text=True)
    assert body.index("贵服务") < body.index("便宜服务")


def test_goods_list_filter_by_trade_type(app, client):
    author = _user("20240001", "阿林")
    _goods(author, "在售显示器", trade_type="sell")
    _goods(author, "求购键盘", trade_type="buy")

    body = client.get("/goods?trade_type=buy").get_data(as_text=True)
    assert "求购键盘" in body
    assert "在售显示器" not in body


def test_task_list(app, client):
    author = _user("20240001", "阿林")
    _task(author, "代取快递")
    _task(author, "帮忙搬行李")

    body = client.get("/tasks").get_data(as_text=True)
    assert "代取快递" in body
    assert "帮忙搬行李" in body


def test_list_pagination(app, client):
    author = _user("20240001", "阿林")
    for index in range(15):
        _service(author, f"服务 {index:02d}")

    body = client.get("/services").get_data(as_text=True)
    assert "共 15 条" in body
    # 默认按发布时间倒序，同一秒创建时按 id 倒序，所以第一页是 14—03
    assert "服务 03" in body
    assert "服务 02" not in body

    body = client.get("/services?page=2").get_data(as_text=True)
    assert "服务 02" in body
    assert "服务 03" not in body


def test_page_out_of_range_falls_back_to_valid_page(app, client):
    """FR-I03：页码越界收敛到有效范围，不报错也不显示空列表。

    早先 page=99 会渲染一个空列表，但页脚还写着"共 N 条"，
    看着像数据没了。
    """
    author = _user("20240001", "阿林")
    _service(author, "唯一服务")

    response = client.get("/services?page=99")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "唯一服务" in body
    assert "没有找到符合条件的内容" not in body


def test_filter_conditions_preserved_in_url(app, client):
    """FR-I02：筛选条件在 URL 中保留。"""
    author = _user("20240001", "阿林")
    _service(author, "装系统服务")

    category_id = _category("service", "系统安装").id
    # 造够 13 条，分页组件才会渲染，翻页链接里要带上筛选条件
    for index in range(13):
        _service(author, f"装系统服务 {index:02d}")

    response = client.get(f"/services?category_id={category_id}&sort=price_asc")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert f"category_id={category_id}" in body
    assert "sort=price_asc" in body


# ------------------------------------------------------------
# FR-I01 全局搜索
# ------------------------------------------------------------
def test_search_matches_title(app, client):
    author = _user("20240001", "阿林")
    _service(author, "Windows 重装服务")
    _service(author, "英语四级辅导")

    body = client.get("/search?q=Windows").get_data(as_text=True)
    # 命中关键词会被高亮（FR-I01），所以标题里的文字被 <mark> 拆开了
    assert "<mark>Windows</mark>" in body
    assert "英语四级辅导" not in body


def test_search_matches_description(app, client):
    author = _user("20240001", "阿林")
    _service(author, "普通标题", description="可以帮你安装各类正版软件")
    _service(author, "另一个标题", description="提供摄影后期服务")

    body = client.get("/search?q=正版软件").get_data(as_text=True)
    assert "普通标题" in body
    assert "另一个标题" not in body


def test_search_groups_by_type(app, client):
    author = _user("20240001", "阿林")
    _service(author, "代取快递服务")
    _goods(author, "代取快递用的小推车")
    _task(author, "代取快递任务")

    body = client.get("/search?q=代取快递").get_data(as_text=True)
    assert "技能服务" in body
    assert "二手集市" in body
    assert "悬赏任务" in body


def test_search_empty_keyword_shows_hint(app, client):
    response = client.get("/search")
    assert response.status_code == 200
    assert "请输入关键词" in response.get_data(as_text=True)


def test_search_escapes_like_wildcards(app, client):
    """搜 '100%' 不能变成通配符匹配（FR-I01）。"""
    author = _user("20240001", "阿林")
    _service(author, "满 100% 新教材")
    _service(author, "普通服务")

    body = client.get("/search?q=100%25").get_data(as_text=True)
    assert "新教材" in body
    assert "<mark>100%</mark>" in body
    # 如果通配符没转义，"%" 会匹配到全部内容
    assert "普通服务" not in body


def test_search_escapes_underscore(app, client):
    author = _user("20240001", "阿林")
    _service(author, "Python 教程")
    _service(author, "普通服务")

    body = client.get("/search?q=Python").get_data(as_text=True)
    assert "教程" in body
    assert "<mark>Python</mark>" in body
    assert "普通服务" not in body


def test_search_api(app, client):
    author = _user("20240001", "阿林")
    _service(author, "Windows 重装服务")

    response = client.get("/api/search?q=Windows")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["code"] == 0
    assert payload["data"]["total"] == 1
    assert payload["data"]["results"]["services"]["items"][0]["title"] == "Windows 重装服务"


def test_search_api_empty_keyword(app, client):
    response = client.get("/api/search")
    assert response.status_code == 200
    assert response.get_json()["data"]["total"] == 0


# ------------------------------------------------------------
# TC-11 XSS 与注入
# ------------------------------------------------------------
def test_xss_in_content_is_escaped(app, client):
    """内容里的 <script> 不能被执行。"""
    author = _user("20240001", "阿林")
    _service(author, "<script>alert(1)</script>危险标题")

    body = client.get("/services").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body


def test_xss_in_search_keyword_is_escaped(app, client):
    """搜 <script> 时关键词高亮不能引入可执行 HTML（FR-I01 + TC-11）。"""
    author = _user("20240001", "阿林")
    _service(author, "普通标题")

    response = client.get("/search?q=<script>alert(1)</script>")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "<script>alert(1)</script>" not in body


def test_sql_injection_in_search_is_safe(app, client):
    """搜 ' OR 1=1 -- 不能报错，也不能返回全部内容。"""
    author = _user("20240001", "阿林")
    _service(author, "装系统服务")
    _service(author, "修电脑服务")

    response = client.get("/search?q=%27%20OR%201%3D1%20--")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "没有匹配的" in body
    assert "装系统服务" not in body


def test_sql_injection_in_filter_is_safe(app, client):
    response = client.get("/services?category_id=1%20OR%201%3D1")
    assert response.status_code == 200


# ------------------------------------------------------------
# 详情页
# ------------------------------------------------------------
def test_service_detail(app, client):
    author = _user("20240001", "阿林")
    service = _service(author, "Windows 重装服务")

    response = client.get(f"/services/{service.id}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Windows 重装服务" in body
    assert "阿林" in body
    assert "信用" in body


def test_detail_increments_view_count(app, client):
    author = _user("20240001", "阿林")
    service = _service(author, "Windows 重装服务")

    client.get(f"/services/{service.id}")
    client.get(f"/services/{service.id}")
    assert db.session.get(Service, service.id).view_count == 2


def test_detail_of_hidden_content_404(app, client):
    author = _user("20240001", "阿林")
    service = _service(author, "待审核服务", status="pending")

    response = client.get(f"/services/{service.id}")
    assert response.status_code == 404


def test_detail_of_missing_content_404(app, client):
    assert client.get("/services/999999").status_code == 404
