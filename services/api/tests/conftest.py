import os

# Set before any app module reads settings: jobs run in-process right after
# commit and no mail is sent, so tests are deterministic.
os.environ.setdefault("JOBS_MODE", "inline")
os.environ.setdefault("SMTP_ENABLED", "false")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("PARTNER_APPLICATION_RATE_LIMIT", "1000")
