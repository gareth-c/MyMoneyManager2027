"""Gunicorn configuration for MyMoneyManager."""
# pylint: disable=invalid-name

import multiprocessing
import os

# Server Socket
bind = "0.0.0.0:5051"
backlog = 2048

# Worker Processes
workers = max(2, multiprocessing.cpu_count())
worker_class = "sync"
worker_connections = 1000
timeout = 30
keepalive = 2

# Logging
accesslog = "-"
errorlog = "-"
loglevel = "info"
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

# Server Mechanics
daemon = False
pidfile = None
umask = 0o077  # files the app creates are for its own account only
user = None
group = None
tmp_upload_dir = None

# Application
raw_env = [f"FLASK_DEBUG={os.environ.get('FLASK_DEBUG', '0')}"]

# SSL (uncomment if using SSL)
# keyfile = "/path/to/keyfile"
# certfile = "/path/to/certfile"
# ssl_version = "TLSv1_2"
