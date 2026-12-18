"""Gunicorn 配置。

    gunicorn -c gunicorn.conf.py "app:create_app()"

服务器部署最容易踩的坑是**工作目录**：gunicorn 默认继承启动它的那个 shell 的
工作目录，systemd 拉起时往往是 `/`（或用户家目录），不是项目目录。
工作目录一变，相对路径（数据库、上传目录）就跟着漂，表现就是
`sqlite3.OperationalError: unable to open database file`。

两道防线：
  * 这里 `chdir` 到项目根目录；
  * app/config.py 把相对路径按**项目根目录**解析，不按进程工作目录。

bind 默认只监听 127.0.0.1，前面由 Nginx 反代；直接对外暴露时改成
`GUNICORN_BIND=0.0.0.0:8000` 并配上防火墙。
"""

import multiprocessing
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# ---- 网络 ----
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")

# ---- 工作目录：固定到项目根 ----
chdir = str(BASE_DIR)

# ---- 进程模型 ----
# SQLite 靠 WAL + busy_timeout 应对并发写，worker 不用开太多；
# 线程模型下每个 worker 内部并发处理请求，更适合 IO 密集的小站。
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
preload_app = False  # 先 fork 再建应用，避免主进程提前打开数据库连接

# ---- 日志：写 stdout/stderr，由 systemd 收集 ----
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

# ---- Nginx 反代时取真实客户端 IP ----
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "127.0.0.1")

# CPU 亲和性交给 systemd（CPUSet=），这里不设
