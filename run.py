"""启动入口：python run.py（或 Docker 中运行）。"""
import os

from app import create_app, seed_demo

app = create_app()
seed_demo(app.config["DB"])

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False)
