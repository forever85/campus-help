"""列表页筛选条：下拉框一改就筛选 + 窄屏折叠成「筛选」按钮（第 8 批）。

用户反馈"二手集市分类，点击不同的选项筛选后没有反应"。查下来服务端是好的：
分类筛选会生效（``/goods?category_id=8`` 只剩该分类的内容），下拉框的选中态
也正确；问题在于**改完下拉框不会自动提交**——得再点一次「筛选」按钮，
而那个按钮在窄屏上被挤到筛选条下面，用户很容易漏掉，就以为"点了没反应"。

顺带把 SRS 9.2 写着、却一直没做的补上：**移动端把筛选条折叠成「筛选」按钮**
（窄屏上整条筛选铺开既占地方、按钮又容易被漏掉）。

技能服务、二手集市、悬赏任务三个列表页共用 ``content/list.html``，
所以这里改一处，三处都生效。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Goods
from app.services import auth_service

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JS_TEST = Path(__file__).resolve().parent / "js" / "filter_autosubmit.test.js"


# ------------------------------------------------------------
# 造数据
# ------------------------------------------------------------
def _goods(author_id: int, category_id: int, title: str) -> Goods:
    row = Goods(
        user_id=author_id,
        category_id=category_id,
        trade_type="sell",
        title=title,
        description="九成新，校内自提，可现场验货。",
        price_cents=48000,
        condition="like_new",
        trade_method="pickup",
        campus_id=1,
        location="东区宿舍楼下",
        status="on_sale",
    )
    db.session.add(row)
    db.session.commit()
    return row


# ------------------------------------------------------------
# 服务端：按分类筛选本来就是对的（别把它改坏了）
# ------------------------------------------------------------
def test_goods_list_filters_by_category(app, client):
    """带 category_id 访问时，只剩该分类的内容。"""
    author = auth_service.register_user("20240001", "阿林", "campus123")
    _goods(author.id, 8, "教材书")
    _goods(author.id, 9, "旧手机")

    body = client.get("/goods?category_id=8").get_data(as_text=True)

    assert "教材书" in body
    assert "旧手机" not in body
    assert "共 1 条" in body


def test_goods_list_marks_the_selected_category(app, client):
    """下拉框要显示当前选中的分类，否则用户不知道自己筛的是哪个。"""
    author = auth_service.register_user("20240001", "阿林", "campus123")
    _goods(author.id, 9, "旧手机")

    body = client.get("/goods?category_id=9").get_data(as_text=True)

    assert re.search(r'<option value="9"\s+selected', body), "下拉框没有把当前分类标成选中"


# ------------------------------------------------------------
# 前端：改完下拉框自动提交
# ------------------------------------------------------------
def test_list_template_marks_the_filter_form(app):
    """筛选表单要挂上 data-auto-submit，app.js 靠它认哪些表单能自动提交。"""
    template = (
        PROJECT_ROOT / "app" / "templates" / "content" / "list.html"
    ).read_text(encoding="utf-8")

    assert "data-auto-submit" in template


def test_app_js_has_auto_submit_handler(app):
    """app.js 里要有 change 监听，否则下拉框改了还是不动。"""
    script = (PROJECT_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")

    assert "addEventListener('change'" in script
    assert "data-auto-submit" in script


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能跑前端脚本测试")
def test_select_change_submits_the_filter_form():
    """前端脚本行为：筛选条里的下拉框一改就提交表单。"""
    result = subprocess.run(
        ["node", str(JS_TEST)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ------------------------------------------------------------
# 窄屏折叠（SRS 9.2「移动端折叠为筛选按钮」）
# ------------------------------------------------------------
def test_mobile_filter_button_exists(app, client):
    """窄屏上要有「筛选」按钮把折叠面板打开。"""
    body = client.get("/goods").get_data(as_text=True)

    assert 'data-bs-toggle="collapse"' in body
    assert 'data-bs-target="#list-filter"' in body
    assert 'id="list-filter"' in body
    # 按钮只在窄屏出现（宽屏筛选条常驻，不需要它）
    assert "d-md-none" in body


def test_mobile_filter_button_shows_active_count(app, client):
    """折叠起来之后看不见选了哪几项，按钮上要标出筛选条件的个数。"""
    body = client.get("/goods?category_id=8&campus_id=2").get_data(as_text=True)

    assert "筛选（2）" in body


def test_mobile_filter_button_shows_no_count_without_filters(app, client):
    """没有筛选条件时不带数字，免得显示成"筛选（0）"。"""
    body = client.get("/goods").get_data(as_text=True)

    assert "筛选（0）" not in body


def test_filter_panel_is_visible_on_wide_screens(app, client):
    """宽屏（>=768px）筛选条要常驻显示：d-md-block 覆盖 Bootstrap 的 display:none。"""
    body = client.get("/goods").get_data(as_text=True)

    assert 'class="collapse d-md-block" id="list-filter"' in body


def test_no_js_fallback_keeps_the_filter_visible(app, client):
    """没有 JavaScript 就展开不了折叠面板，那还不如直接显示出来。"""
    body = client.get("/goods").get_data(as_text=True)

    assert "<noscript>" in body
    assert "#list-filter { display: block !important; }" in body


def test_active_filter_count_helper():
    """active_count() 数的是筛选条件，不含排序（排序一直有默认值）。"""
    from app.services.content_service import ContentFilters

    assert ContentFilters().active_count() == 0
    assert ContentFilters(category_id=8).active_count() == 1
    assert ContentFilters(category_id=8, campus_id=2, condition="new").active_count() == 3
    assert ContentFilters(sort="price_asc").active_count() == 0
    assert ContentFilters(keyword="显示器", min_price=100).active_count() == 2
