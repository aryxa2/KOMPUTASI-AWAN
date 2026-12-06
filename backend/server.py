"""JSON HTTP API. Supports local dev server and Vercel Python serverless handler."""
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .database import (DEFAULT_DB, DEFAULT_REGISTER_ROLE, camera_dict,
                       check_password, connect, hash_password, initialize,
                       user_profile)

LOG = logging.getLogger('transitin.api')
VERCEL_SECRET = os.getenv('SESSION_SECRET', 'transitin-vercel-demo-secret').encode('utf-8')


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class ServerState:
    def __init__(self, db_path=DEFAULT_DB, allowed_origins=None, allow_same_host=False):
        initialize(db_path)
        self.db_path = db_path
        self.allowed_origins = set(allowed_origins or [])
        self.allow_same_host = allow_same_host
        self.simulation_time = datetime.now(timezone.utc)
        self.attempts = {}
        self.attempts_lock = threading.Lock()


class APIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db_path=DEFAULT_DB, allowed_origins=None):
        state = ServerState(db_path, allowed_origins)
        self.db_path = state.db_path
        self.allowed_origins = state.allowed_origins
        self.allow_same_host = state.allow_same_host
        self.simulation_time = state.simulation_time
        self.attempts = state.attempts
        self.attempts_lock = state.attempts_lock
        super().__init__(address, APIHandler)


class APIHandler(BaseHTTPRequestHandler):
    server_version = 'TransitInAPI/1.0'

    @property
    def ctx(self):
        return getattr(self, '_ctx', None) or self.server

    def log_message(self, fmt, *args):
        client = self.client_address[0] if self.client_address else '-'
        LOG.info('%s %s', client, fmt % args)

    def respond(self, status, data, cookie=None):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if cookie:
            if self.headers.get('X-Forwarded-Proto') == 'https' and 'Secure' not in cookie:
                cookie += '; Secure'
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(body)

    def _origin_allowed(self, origin):
        if origin in self.ctx.allowed_origins:
            return True
        if self.ctx.allow_same_host:
            host = self.headers.get('Host', '')
            if host and origin in (f'https://{host}', f'http://{host}'):
                return True
        return False

    def json_body(self):
        if self.headers.get('X-TransitIn-Client') != 'web':
            raise APIError(403, 'Header klien tidak valid.')
        origin = self.headers.get('Origin')
        if origin and not self._origin_allowed(origin):
            raise APIError(403, 'Origin tidak diizinkan.')
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            raise APIError(415, 'Gunakan Content-Type application/json.')
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise APIError(400, 'Content-Length tidak valid.')
        if length < 0 or length > 16_384:
            self.close_connection = True
            raise APIError(413, 'Data permintaan terlalu besar.')
        try:
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            raise APIError(400, 'JSON tidak valid.')
        if not isinstance(body, dict):
            raise APIError(400, 'Body harus berupa objek JSON.')
        return body

    def text_field(self, body, field, maximum=254):
        value = body.get(field, '')
        if not isinstance(value, str) or len(value) > maximum:
            raise APIError(400, f'Kolom {field} tidak valid.')
        return value.strip() if field != 'password' else value

    def session_token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
            return cookie['transitin_session'].value if 'transitin_session' in cookie else ''
        except Exception:
            return ''

    def _verify_stateless_token(self, token):
        parts = token.split('.')
        if len(parts) != 4:
            return None
        nonce, admin_id_s, expires_s, sig = parts
        payload = f'{nonce}.{admin_id_s}.{expires_s}'.encode('utf-8')
        expected = hmac.new(VERCEL_SECRET, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            if int(expires_s) <= time.time():
                return None
            return int(admin_id_s)
        except ValueError:
            return None

    def admin(self, db):
        raw_token = self.session_token()
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        row = db.execute('''SELECT a.id,a.name,a.email,a.role,a.nim,a.refresh_seconds
            FROM sessions s JOIN admins a ON a.id=s.admin_id
            WHERE s.token_hash=? AND s.expires_at>?''', (token_hash, time.time())).fetchone()
        if not row and os.getenv('VERCEL'):
            admin_id = self._verify_stateless_token(raw_token)
            if admin_id is not None:
                row = db.execute('SELECT id,name,email,role,nim,refresh_seconds FROM admins WHERE id=?',
                                 (admin_id,)).fetchone()
        if not row:
            raise APIError(401, 'Sesi berakhir. Silakan masuk kembali.')
        return user_profile(row)

    def require_permission(self, user, permission):
        if permission not in user['permissions']:
            raise APIError(403, 'Akses ditolak. Peran Anda tidak memiliki izin untuk fitur ini.')

    def rate_limit(self, action, limit=8):
        ip = self.client_address[0] if self.client_address else self.headers.get('X-Forwarded-For', 'vercel')
        key = (ip, action)
        with self.ctx.attempts_lock:
            now = time.monotonic()
            times = [t for t in self.ctx.attempts.get(key, []) if now-t < 60]
            if len(times) >= limit:
                raise APIError(429, 'Terlalu banyak percobaan. Coba lagi setelah 1 menit.')
            self.ctx.attempts[key] = times + [now]

    def do_GET(self):
        self.dispatch('GET')

    def do_POST(self):
        self.dispatch('POST')

    def do_PUT(self):
        self.respond(405, {'error':'Metode tidak didukung.'})

    do_DELETE = do_PUT

    def dispatch(self, method):
        try:
            path = urlsplit(self.path).path
            query = parse_qs(urlsplit(self.path).query)
            if method == 'GET' and path == '/api/health':
                return self.respond(200, {'status':'ok','service':'TransitIn HTTP API','mode':'simulation'})
            body = self.json_body() if method == 'POST' else {}
            if not os.path.exists(self.ctx.db_path):
                initialize(self.ctx.db_path)
            with connect(self.ctx.db_path) as db:
                if method == 'POST' and path == '/api/register':
                    self.rate_limit('register', 5)
                    return self.register(db, body)
                if method == 'POST' and path == '/api/login':
                    self.rate_limit('login')
                    return self.login(db, body)
                if method == 'POST' and path == '/api/forgot-password':
                    self.rate_limit('forgot', 5)
                    email = self.text_field(body, 'email')
                    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
                        raise APIError(400, 'Format email tidak valid.')
                    return self.respond(200, {'message':'Permintaan reset disimulasikan. Email belum dikirim; gunakan akun demo atau hubungi pengelola.', 'simulated':True})
                current = self.admin(db)
                if method == 'GET' and path == '/api/me':
                    return self.respond(200, {'user':current})
                if method == 'POST' and path == '/api/logout':
                    hashed = hashlib.sha256(self.session_token().encode()).hexdigest()
                    db.execute('DELETE FROM sessions WHERE token_hash=?', (hashed,))
                    db.commit()
                    return self.respond(200, {'message':'Berhasil keluar.'},
                        'transitin_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0')
                if method == 'POST' and path == '/api/settings':
                    name = self.text_field(body, 'name', 80)
                    interval = body.get('refresh_seconds')
                    if len(name) < 2 or type(interval) is not int or interval not in (0,30,60):
                        raise APIError(400, 'Nama minimal 2 karakter; interval 0, 30, atau 60 detik.')
                    db.execute('UPDATE admins SET name=?,refresh_seconds=? WHERE id=?', (name,interval,current['id']))
                    db.commit()
                    return self.respond(200, {'message':'Preferensi tersimpan.', 'user':self.admin(db)})
                if method == 'GET' and path == '/api/dashboard':
                    self.require_permission(current, 'activity')
                    period = query.get('period', ['today'])[0]
                    row = db.execute('SELECT * FROM analytics WHERE period=?', (period,)).fetchone()
                    if not row:
                        raise APIError(400, 'Periode tidak valid.')
                    payload = {'metrics':dict(row), 'sample':True,
                               'updated_at':self.ctx.simulation_time.isoformat()}
                    if 'cameras' in current['permissions']:
                        counts = db.execute('SELECT count(*) total, sum(online) online FROM cameras').fetchone()
                        payload['cctv'] = dict(counts)
                    return self.respond(200, payload)
                if method == 'GET' and path == '/api/activity':
                    self.require_permission(current, 'activity')
                    period = query.get('period', ['today'])[0]
                    if period not in ('today','yesterday','7d','30d'):
                        raise APIError(400, 'Periode tidak valid.')
                    rows = db.execute('SELECT hour,users FROM activity WHERE period=? ORDER BY hour', (period,))
                    return self.respond(200, {'items':[dict(r) for r in rows], 'period':period, 'sample':True})
                if method == 'GET' and (path == '/api/cameras' or path.startswith('/api/cameras/')):
                    self.require_permission(current, 'cameras')
                    rows = db.execute('''SELECT c.*,s.name station FROM cameras c JOIN stations s ON s.id=c.station_id ORDER BY c.id''')
                    cameras = [camera_dict(r,self.ctx.simulation_time) for r in rows]
                    if path != '/api/cameras':
                        camera = next((c for c in cameras if c['id'] == path.split('/')[-1]),None)
                        if not camera:
                            raise APIError(404, 'Kamera tidak ditemukan.')
                        # Fixed classroom history; timestamps are relative to snapshot, not a live feed.
                        history = [{'minutes_ago':n, 'people':max(0,camera['people']+delta) if camera['online'] else None}
                                   for n,delta in [(30,-10),(20,-4),(10,3),(0,0)]]
                        return self.respond(200, {'camera':camera,'history':history,'sample':True})
                    return self.respond(200, {'items':cameras,'sample':True})
                if method == 'GET' and path == '/api/stations':
                    self.require_permission(current, 'map')
                    rows = db.execute('SELECT * FROM stations')
                    stations = []
                    for row in rows:
                        station = dict(row)
                        camera = db.execute('SELECT * FROM cameras WHERE station_id=? ORDER BY id LIMIT 1',(row['id'],)).fetchone()
                        station['camera_id'] = camera['id'] if camera else None
                        station['density'] = camera_dict(camera,self.ctx.simulation_time)['density'] if camera else 'Tidak tersedia'
                        station['scope'] = 'Area kamera contoh; bukan total stasiun'
                        stations.append(station)
                    return self.respond(200, {'items':stations, 'sample':True})
                if method == 'GET' and path == '/api/schedules':
                    self.require_permission(current, 'schedules')
                    params, conditions = [], []
                    for key,column in [('service','j.service'),('station','j.station_id')]:
                        value = query.get(key,[''])[0]
                        if value:
                            if len(value) > 60:
                                raise APIError(400, 'Filter terlalu panjang.')
                            conditions.append(column+'=?')
                            params.append(value)
                    search = query.get('q',[''])[0][:100]
                    if search:
                        conditions.append('(s.name LIKE ? OR j.destination LIKE ?)')
                        params += ['%'+search+'%']*2
                    where = ' WHERE '+' AND '.join(conditions) if conditions else ''
                    order = 'DESC' if query.get('order',['asc'])[0] == 'desc' else 'ASC'
                    rows = db.execute('SELECT j.*,s.name station FROM schedules j JOIN stations s ON s.id=j.station_id'+where+' ORDER BY departure '+order,params)
                    stations = [dict(r) for r in db.execute('SELECT id, name FROM stations ORDER BY name')]
                    return self.respond(200, {'items':[dict(r) for r in rows], 'stations':stations, 'sample':True,'timezone':'Asia/Jakarta'})
                raise APIError(404, 'Endpoint tidak ditemukan.')
        except APIError as error:
            self.respond(error.status, {'error':error.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            LOG.exception('API error')
            self.respond(500, {'error':'Terjadi gangguan server. Coba lagi.'})

    def register(self, db, body):
        name = self.text_field(body,'name',80)
        email = self.text_field(body,'email').lower()
        password = self.text_field(body,'password',128)
        invitation = self.text_field(body,'invitation',100)
        if len(name) < 2:
            raise APIError(400,'Nama lengkap minimal 2 karakter.')
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):
            raise APIError(400,'Format email tidak valid.')
        if len(password) < 8:
            raise APIError(400,'Kata sandi minimal 8 karakter.')
        if body.get('password_confirmation') != password:
            raise APIError(400,'Konfirmasi kata sandi tidak sama.')
        if body.get('accept_terms') is not True:
            raise APIError(400,'Persetujuan ketentuan diperlukan.')
        hashed = hash_password(password)
        # Serialize invitation consumption and duplicate email handling in one transaction.
        db.execute('BEGIN IMMEDIATE')
        invite = db.execute('SELECT * FROM invitations WHERE code=?',(invitation,)).fetchone()
        if not invite or invite['remaining_uses'] <= 0 or datetime.fromisoformat(invite['expires_at']) <= datetime.now(timezone.utc):
            raise APIError(400,'Kode undangan tidak valid, habis, atau kedaluwarsa.')
        try:
            db.execute('INSERT INTO admins(name,email,password_hash,role) VALUES (?,?,?,?)',
                       (name,email,hashed,DEFAULT_REGISTER_ROLE))
        except sqlite3.IntegrityError:
            raise APIError(409,'Email sudah terdaftar. Silakan masuk.')
        db.execute('UPDATE invitations SET remaining_uses=remaining_uses-1 WHERE code=?',(invitation,))
        db.commit()
        self.respond(201, {'message':'Akun pengelola berhasil dibuat. Silakan masuk.'})

    def login(self, db, body):
        email = self.text_field(body,'email').lower()
        password = self.text_field(body,'password',128)
        row = db.execute('SELECT * FROM admins WHERE email=?',(email,)).fetchone()
        # Hash comparison also performed for unknown emails to reduce timing discrepancy.
        fallback = db.execute('SELECT password_hash FROM admins ORDER BY id LIMIT 1').fetchone()[0]
        valid = check_password(password,row['password_hash'] if row else fallback)
        if not row or not valid:
            raise APIError(401,'Email atau kata sandi tidak sesuai.')
        duration = 7*86400 if body.get('remember') is True else 8*3600
        expires_at = int(time.time()) + duration
        if os.getenv('VERCEL'):
            nonce = secrets.token_hex(16)
            payload = f'{nonce}.{row["id"]}.{expires_at}'.encode('utf-8')
            sig = hmac.new(VERCEL_SECRET, payload, hashlib.sha256).hexdigest()
            token = f'{nonce}.{row["id"]}.{expires_at}.{sig}'
        else:
            token = secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE expires_at<=?',(time.time(),))
        db.execute('INSERT INTO sessions VALUES (?,?,?)',
                   (hashlib.sha256(token.encode()).hexdigest(),row['id'],expires_at))
        db.commit()
        cookie = f'transitin_session={token}; HttpOnly; SameSite=Lax; Path=/'
        if body.get('remember') is True:
            cookie += f'; Max-Age={duration}'
        user = user_profile(row)
        self.respond(200,{'message':'Berhasil masuk.','user':user},cookie)
