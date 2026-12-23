import os
from flask import request
from app import create_app
password = os.environ['APP_PASSWORD']
app = create_app(os.getenv('DB_PATH', 'briefready.db'))
@app.before_request
def lock():
    a = request.authorization
    if not a or a.password != password:
        return 'Password required', 401, {'WWW-Authenticate': 'Basic'}

