"""The suite also runs on a deployed edge guest, as root. Nothing in it may write the
guest's real /etc/nginx: point the request-log installer (Codebase/request_log.py) at a
directory that does not exist unless a test passes its own."""
import os

os.environ.setdefault("EDGEGATE_NGINX_DIR", "/nonexistent/edgegate-tests/nginx")
