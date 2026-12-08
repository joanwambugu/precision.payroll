import os

class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "pt-local-dev-secret-change-me")
    DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.environ.get("DB_PORT", 3306))
    DB_NAME = os.environ.get("DB_NAME", "precision_payroll")
    DB_USER = os.environ.get("DB_USER", "root")
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
    PAYSLIP_DIR = os.path.join(os.path.dirname(__file__), "storage", "payslips")