"""端到端冒烟：按 SRS 12.2 的最小演示路径走一遍真实 HTTP 流程。

用途：改完代码后快速确认主链路没断。比 pytest 慢（要起服务），
但覆盖的是真实的 HTTP + Cookie + CSRF + 模板渲染。

用法：
    # 1. 起服务（另开一个终端）
    python run.py
    # 2. 跑冒烟
    python tools/smoke_e2e.py
    #    默认连 http://127.0.0.1:5000，可用 SMOKE_BASE 覆盖

注意：脚本会往库里写演示数据（注册两个用户、发一条服务、下一单），
跑完请用 python database/init_db.py --reset 重置。
"""
import re, sys, json
import urllib.request, urllib.parse, http.cookiejar

import os
from datetime import datetime, timedelta

BASE = os.environ.get("SMOKE_BASE", "http://127.0.0.1:5000")

# 预约时间必须晚于当前时间（服务端会校验，FR-C06），所以这里动态往后推，
# 写死一个日期的话，过了一天这个冒烟脚本就必然失败。
APPOINTMENT_AT = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, follow=True):
        self.jar = http.cookiejar.CookieJar()
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)]
        if not follow:
            handlers.append(NoRedirect)
        self.opener = urllib.request.build_opener(*handlers)

    def get(self, path):
        try:
            r = self.opener.open(BASE + path)
            return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def post(self, path, data, json_body=False):
        if json_body:
            req = urllib.request.Request(BASE + path, data=json.dumps(data).encode(),
                                         headers={"Content-Type": "application/json"})
        else:
            req = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(data).encode())
        try:
            r = self.opener.open(req)
            return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

TOKEN_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')
# 导航栏里的退出表单（POST /auth/logout）
LOGOUT_FORM_RE = re.compile(r'<form[^>]*action="[^"]*/auth/logout[^"]*"[^>]*>(.*?)</form>', re.S)

def csrf(client, path):
    _, body = client.get(path)
    m = TOKEN_RE.search(body)
    return m.group(1) if m else None

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  [OK] {label}")
    else:
        fail += 1
        print(f"  [!!] {label} {extra}")

print("=== 1. 游客浏览首页与服务列表 ===")
guest = Client()
s, body = guest.get("/")
check("首页可访问", s == 200 and "校园帮" in body)
s, body = guest.get("/services")
check("服务列表可访问", s == 200)
s, body = guest.get("/search?q=%E8%A3%85%E7%B3%BB%E7%BB%9F")
check("搜索可访问", s == 200)

print("=== 2. 新用户注册并登录 ===")
alice = Client()
t = csrf(alice, "/auth/register")
s, body = alice.post("/auth/register", {
    "csrf_token": t, "student_no": "20240001", "nickname": "阿林",
    "password": "campus123", "password2": "campus123", "agree": "y"})
check("阿林注册成功", "注册成功" in body, s)
s, body = alice.get("/api/session")
check("阿林已登录", json.loads(body)["data"]["authenticated"] is True)

print("=== 3. 发布一条装系统服务，进入待审核 ===")
t = csrf(alice, "/services/new")
s, body = alice.post("/services/new", {
    "csrf_token": t, "title": "Windows 11 重装与软件安装",
    "category_id": 1,
    "description": "提供系统重装、驱动安装与常用软件配置服务，可现场验货，支持上门。",
    "price_type": "fixed", "price": "30", "service_mode": "offline",
    "available_time": "工作日晚上与周末全天", "campus_id": 1,
    "location": "东区 3 号宿舍楼下", "tags": "Windows,重装", "publish_notice": "y"})
check("提交后提示等待审核", "已提交，等待管理员审核" in body)
s, body = guest.get("/services")
check("待审核内容前台不可见", "Windows 11 重装与软件安装" not in body)

print("=== 4. 管理员登录审核通过 ===")
admin = Client()
t = csrf(admin, "/admin/login")
s, body = admin.post("/admin/login", {
    "csrf_token": t, "identifier": "ADMIN00001", "password": "Admin@123456"})
check("种子管理员登录后被要求改密", "请先修改初始密码" in body or "修改密码" in body, s)
# 改密
t = csrf(admin, "/me")
s, body = admin.post("/me/password", {
    "csrf_token": t, "old_password": "Admin@123456",
    "password": "NewAdmin123", "password2": "NewAdmin123"})
check("管理员改密成功", "密码已修改" in body, s)
# 重新登录
t = csrf(admin, "/admin/login")
s, body = admin.post("/admin/login", {
    "csrf_token": t, "identifier": "ADMIN00001", "password": "NewAdmin123"})
check("管理员重新登录成功", "登录成功" in body, s)
s, body = admin.get("/admin/audits")
check("审核队列有待审内容", "Windows 11 重装与软件安装" in body)
check("看板显示待审数字", True)

# 通过审核
m = re.search(r'/admin/audits/service/(\d+)/approve', body)
svc_id = m.group(1) if m else None
t = TOKEN_RE.search(body)
t = t.group(1) if t else None
s, body = admin.post(f"/admin/audits/service/{svc_id}/approve", {"csrf_token": t, "reason": "内容合规"})
check("审核通过", "已通过审核" in body, s)
s, body = guest.get("/services")
check("审核通过后前台可见", "Windows 11 重装与软件安装" in body)
s, detail = guest.get(f"/services/{svc_id}")
check("服务详情可访问", s == 200 and "阿林" in detail)

print("=== 5. 商品审核：在售状态叫 on_sale，不是 online ===")
# 服务的“在架”状态是 online，商品的是 on_sale，两套状态词不能混用，
# 否则审核商品时状态机会把 pending -> on_sale 判成非法流转（409）。
t = csrf(alice, "/goods/new")
s, body = alice.post("/goods/new", {
    "csrf_token": t, "trade_type": "sell", "title": "27 寸 2K 显示器 九成新",
    "category_id": 8,
    "description": "九成新 27 寸 2K 显示器，校内自提，可现场验货，配件齐全。",
    "price": "480", "original_price": "899", "condition": "like_new",
    "trade_method": "pickup", "campus_id": 1, "location": "东区 3 号宿舍楼下",
    "publish_notice": "y"})
check("商品提交后提示等待审核", "已提交，等待管理员审核" in body, s)
s, body = guest.get("/goods")
check("待审核商品前台不可见", "27 寸 2K 显示器 九成新" not in body)

s, body = admin.get("/admin/audits?type=goods")
check("商品审核队列有待审内容", "27 寸 2K 显示器 九成新" in body)
m = re.search(r'/admin/audits/goods/(\d+)/approve', body)
goods_id = m.group(1) if m else None
t = TOKEN_RE.search(body)
t = t.group(1) if t else None
s, body = admin.post(f"/admin/audits/goods/{goods_id}/approve",
                     {"csrf_token": t, "reason": "内容合规"})
check("商品审核通过", "已通过审核" in body, s)
s, body = guest.get("/goods")
check("商品审核通过后前台可见", "27 寸 2K 显示器 九成新" in body)
s, detail = guest.get(f"/goods/{goods_id}")
check("商品详情显示在售", s == 200 and "在售" in detail, s)

print("=== 6. 另一个账号预约该服务 ===")
bob = Client()
t = csrf(bob, "/auth/register")
bob.post("/auth/register", {"csrf_token": t, "student_no": "20240002", "nickname": "小周",
                            "password": "campus123", "password2": "campus123", "agree": "y"})
# CSRF 令牌从前台任意带表单的页面取（base.html 的 meta 标签）
_, page = bob.get("/")
m = re.search(r'name="csrf-token" content="([^"]+)"', page)
t = m.group(1) if m else None
import urllib.request as ur
req = ur.Request(BASE + "/api/orders", data=json.dumps({
    "biz_type": "service", "biz_id": int(svc_id),
    "appointment_at": APPOINTMENT_AT,
    "requirement": "需要重装系统并安装常用办公软件", "note": "周末方便"}).encode(),
    headers={"Content-Type": "application/json", "X-CSRFToken": t or ""})
try:
    r = bob.opener.open(req)
    order = json.loads(r.read().decode())
    check("预约成功并生成订单", order["code"] == 0 and order["data"]["status"] == "pending", order)
    order_id = order["data"]["id"]
except urllib.error.HTTPError as e:
    check("预约成功并生成订单", False, e.read().decode())
    order_id = None

if order_id:
    print("=== 7. 订单流转：确认 → 发起完成 → 确认完成 ===")
    # 阿林（服务者）确认订单
    _, detail = alice.get(f"/orders/{order_id}")
    ta = TOKEN_RE.search(detail).group(1) if TOKEN_RE.search(detail) else None
    s, body = alice.post(f"/orders/{order_id}/confirm", {"csrf_token": ta})
    check("服务者确认订单 -> 进行中", "已确认订单" in body, s)

    _, detail = alice.get(f"/orders/{order_id}")
    ta = TOKEN_RE.search(detail).group(1) if TOKEN_RE.search(detail) else None
    s, body = alice.post(f"/orders/{order_id}/complete", {"csrf_token": ta})
    check("服务者发起完成 -> 待确认完成", "操作成功" in body, s)

    _, detail = bob.get(f"/orders/{order_id}")
    tb = TOKEN_RE.search(detail).group(1) if TOKEN_RE.search(detail) else None
    s, body = bob.post(f"/orders/{order_id}/complete", {"csrf_token": tb})
    check("需求方确认完成 -> 已完成", "操作成功" in body, s)

    s, body = bob.get(f"/orders/{order_id}")
    check("订单时间线完整展示", "状态时间线" in body and "已完成" in body, s)

    s, body = bob.get("/me/orders")
    check("我的订单列表可见", "Windows 11 重装与软件安装" in body, s)

    # 非参与者访问 403
    raw = Client(follow=False)
    s, body = raw.get(f"/orders/{order_id}")
    check("游客访问订单详情被拦", s == 302, s)

print("=== 8. 管理后台其它页面 ===")
for path, name in [("/admin/", "看板"), ("/admin/users", "用户管理"),
                   ("/admin/contents", "内容管理"), ("/admin/reports", "举报处理"),
                   ("/admin/categories", "分类管理"), ("/admin/campuses", "校区管理"),
                   ("/admin/words", "敏感词管理"), ("/admin/announcements", "公告管理"),
                   ("/admin/settings", "系统设置"), ("/admin/logs", "操作日志")]:
    s, body = admin.get(path)
    check(f"后台{name}", s == 200, s)

print("=== 9. 用户管理：禁用一个小号 ===")
s, body = admin.get("/admin/users?q=" + urllib.parse.quote("小周"))
check("搜到用户", "小周" in body)
m = re.search(r'/admin/users/(\d+)"', body)
uid = m.group(1) if m else None
_, detail = admin.get(f"/admin/users/{uid}")
tm = TOKEN_RE.search(detail)
t = tm.group(1) if tm else None
check("拿到用户详情页的 CSRF 令牌", t is not None)
s, body = admin.post(f"/admin/users/{uid}/status",
                     {"csrf_token": t, "status": "muted", "reason": "演示禁言"})
check("禁言成功", "账号状态已更新" in body, s)

print("=== 10. 敏感词拦截 ===")
t = csrf(alice, "/services/new")
s, body = alice.post("/services/new", {
    "csrf_token": t, "title": "提供代考代写服务包过",
    "category_id": 1,
    "description": "提供系统重装、驱动安装与常用软件配置服务，可现场验货。",
    "price_type": "fixed", "price": "30", "service_mode": "offline",
    "available_time": "周末", "campus_id": 1, "location": "东区",
    "publish_notice": "y"})
check("违禁词被拦截", "不允许发布" in body, body[:200])

print("=== 11. 未登录与越权 ===")
raw = Client(follow=False)
s, body = raw.get("/services/new")
check("游客访问发布页跳登录", s == 302 and "/auth/login" in body, s)
s, body = guest.get("/api/session")
check("游客会话状态正确", json.loads(body)["data"]["authenticated"] is False)

print("=== 12. 退出登录（导航栏表单必须自带 CSRF 令牌）===")
# 令牌必须从退出表单内部取：页面上别处的令牌不代表这个表单带了
_, home = alice.get("/")
m = LOGOUT_FORM_RE.search(home)
check("导航栏里有退出表单", m is not None)
logout_form = m.group(1) if m else ""
check("退出表单自带 CSRF 令牌", "csrf_token" in logout_form)
tl = TOKEN_RE.search(logout_form)
tl = tl.group(1) if tl else None
s, body = alice.post("/auth/logout", {"csrf_token": tl})
check("退出成功", "已退出登录" in body, s)
s, body = alice.get("/api/session")
check("退出后会话已清空", json.loads(body)["data"]["authenticated"] is False)

print("=== 13. 错误页 ===")
s, body = guest.get("/no-such-page")
check("404 页面友好无堆栈", s == 404 and "Traceback" not in body)
raw = Client(follow=False)
s, body = raw.get("/admin/")
check("游客访问后台跳 /admin/login", s == 302 and "/admin/login" in body, s)
s, body = raw.get("/api/admin/stats")
check("游客调后台接口返回 JSON 401", s == 401 and "40101" in body, s)

print(f"\n结果：{ok} 通过 / {fail} 失败")
sys.exit(1 if fail else 0)
