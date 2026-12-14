import os, sys


def start(app_dir, data_dir, port):
    """Runs the CourseVault Flask app inside the Android app (blocks forever)."""
    sys.path.insert(0, app_dir)
    os.makedirs(data_dir, exist_ok=True)
    os.environ.update(COURSEVAULT_DATA_DIR=data_dir, COURSEVAULT_HOST="127.0.0.1", COURSEVAULT_APK="1")
    import app as cv
    from waitress import serve
    serve(cv.app, host="127.0.0.1", port=port, threads=8, channel_timeout=600,
          max_request_body_size=cv.app.config["MAX_CONTENT_LENGTH"])
