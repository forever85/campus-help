"""开发服务器入口。

    python run.py                 # 开发模式，默认 http://127.0.0.1:5000
    FLASK_ENV=production python run.py

生产环境用 Gunicorn：
    gunicorn -c gunicorn.conf.py "app:create_app()"
"""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=app.config.get("DEBUG", False))
