"""Production entry point: gunicorn serve:app"""
from app import create_app

app = create_app()
