import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1",
            port=int(os.environ.get("PORT", "5000")))
