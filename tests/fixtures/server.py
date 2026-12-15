"""合成就绪探针，只用于本地交付验收。"""
import json
import os
import signal
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

def stop(*_):
    raise SystemExit(0)


signal.signal(signal.SIGTERM, stop)
server = bool(os.getenv('SPRING_DATASOURCE_URL'))
if server:
    Path('/data/check.txt').write_text('synthetic')
    if os.environ['JIANMI_RESET_SESSIONS'] == 'true':
        Path('/data/reset.txt').write_text('yes')


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        fail = os.getenv('JIANMI_RESET_SESSIONS') == 'true' and Path('/data/fail').exists()
        self.wfile.write(json.dumps(dict(status='error' if fail else 'ok', initialized=False)).encode())


HTTPServer(('0.0.0.0', 8080 if server else 8090), Health).serve_forever()
