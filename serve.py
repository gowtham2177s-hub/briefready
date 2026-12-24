import os, re, secrets
from werkzeug.wrappers import Request
from app import create_app
folder = os.path.dirname(os.getenv('DB_PATH', 'briefready.db')) or '.'
apps = {}
def app(environ, start_response):
    vid = Request(environ).cookies.get('visitor', '')
    new = not re.fullmatch(r'[0-9a-f]{32}', vid)
    if new: vid = secrets.token_hex(16)
    if vid not in apps: apps[vid] = create_app(os.path.join(folder, f'visitor-{vid}.db'))
    def start(status, headers, exc_info=None):
        if new: headers.append(('Set-Cookie', f'visitor={vid}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax'))
        return start_response(status, headers, exc_info)
    return apps[vid](environ, start)
