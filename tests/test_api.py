"""Integration tests through the actual frontend HTTP proxy and backend SQLite."""
import hashlib
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from backend.database import connect
from backend.server import APIServer
from frontend.server import FrontendServer


class HTTPIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.temp.name) / 'test.sqlite3'
        cls.backend = APIServer(('127.0.0.1',0),cls.db_path)
        cls.frontend = FrontendServer(('127.0.0.1',0),cls.backend.server_port)
        cls.origin = f'http://127.0.0.1:{cls.frontend.server_port}'
        cls.backend.allowed_origins.add(cls.origin)
        for server in (cls.backend,cls.frontend):
            threading.Thread(target=server.serve_forever,daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.frontend,cls.backend):
            server.shutdown()
            server.server_close()
        cls.temp.cleanup()

    def setUp(self):
        self.cookie = ''
        self.backend.attempts.clear()

    def request(self,path,method='GET',body=None,headers=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.frontend.server_port)
        values={'Content-Type':'application/json','X-TransitIn-Client':'web','Origin':self.origin,'Cookie':self.cookie}
        values.update(headers or {})
        connection.request(method,path,json.dumps(body) if body is not None else None,values)
        response=connection.getresponse()
        raw=response.read()
        if response.getheader('Set-Cookie'):
            self.cookie=response.getheader('Set-Cookie').split(';')[0]
        data=json.loads(raw) if response.getheader('Content-Type','').startswith('application/json') else raw.decode()
        status=response.status
        connection.close()
        return status,data

    def login(self, email='admin@transitin.id', password='sandi123'):
        status,data=self.request('/api/login','POST',{'email':email,'password':password})
        self.assertEqual(status,200,data)
        return data

    def test_health_and_static_page(self):
        self.assertEqual(self.request('/api/health')[0],200)
        status,page=self.request('/login')
        self.assertEqual(status,200)
        self.assertIn('/app.js',page)
        tim_status,tim_page=self.request('/tim')
        self.assertEqual(tim_status,200)
        self.assertIn('/app.js',tim_page)
        sim_status,sim_js=self.request('/simulation.js')
        self.assertEqual(sim_status,200)
        for expected in (
            'Mochammad Kresna Satriawansyah', '103012430030',
            'Rizky Febriyanto', '103012400173',
            'Muhammad Husni Naufal Kurniawan', '103012400034',
            'Dafa Izul Haq', '103012400316',
        ):
            self.assertIn(expected, sim_js)
        self.assertEqual(self.request('/server.py')[0],404)

    def test_protected_endpoints_require_session(self):
        for path in ('dashboard','stations','cameras','schedules','activity','me'):
            self.assertEqual(self.request('/api/'+path)[0],401)

    def test_login_cookie_logout_invalidates_session(self):
        self.login()
        old=self.cookie
        self.assertEqual(self.request('/api/me')[1]['user']['email'],'admin@transitin.id')
        self.assertEqual(self.request('/api/logout','POST',{})[0],200)
        self.cookie=old
        self.assertEqual(self.request('/api/me')[0],401)

    def test_invalid_credentials_and_rate_limit(self):
        for _ in range(8):
            self.assertEqual(self.request('/api/login','POST',{'email':'no@example.com','password':'bad'})[0],401)
        self.assertEqual(self.request('/api/login','POST',{'email':'no@example.com','password':'bad'})[0],429)

    def test_registration_persistence_duplicate_and_hash(self):
        body={'name':'Penguji Baru','email':'penguji@example.com','password':'Password123!',
              'password_confirmation':'Password123!','invitation':'TRANSITIN-ADM-2025','accept_terms':True,
              'role':'administrator'}
        self.assertEqual(self.request('/api/register','POST',body)[0],201)
        self.assertEqual(self.request('/api/register','POST',body)[0],409)
        with connect(self.db_path) as db:
            row=db.execute('SELECT password_hash, role FROM admins WHERE email=?',(body['email'],)).fetchone()
            self.assertTrue(row[0].startswith('pbkdf2_sha256$'))
            self.assertNotIn('Password123!',row[0])
            self.assertNotEqual(row[1],'administrator')
        self.assertEqual(self.request('/api/login','POST',body)[0],200)
        user=self.request('/api/me')[1]['user']
        self.assertEqual(user['name'],'Penguji Baru')
        self.assertNotEqual(user['role'],'administrator')
        self.assertEqual(self.request('/api/cameras')[0],403)

    def test_role_based_access_control(self):
        cases = [
            ('admin@transitin.id', 'administrator', 'overview',
             ['/api/dashboard', '/api/activity', '/api/cameras', '/api/cameras/CAM-01', '/api/stations', '/api/schedules'],
             []),
            ('rizky@transitin.id', 'analis_pengguna', 'activity',
             ['/api/dashboard', '/api/activity'],
             ['/api/cameras', '/api/cameras/CAM-01', '/api/stations', '/api/schedules']),
            ('husni@transitin.id', 'operator_stasiun', 'cameras',
             ['/api/cameras', '/api/cameras/CAM-01', '/api/stations'],
             ['/api/dashboard', '/api/activity', '/api/schedules']),
            ('dafa@transitin.id', 'operator_jadwal', 'schedules',
             ['/api/schedules'],
             ['/api/dashboard', '/api/activity', '/api/cameras', '/api/cameras/CAM-01', '/api/stations']),
        ]
        for email, expected_role, expected_section, allowed, forbidden in cases:
            self.cookie = ''
            login_data = self.login(email)
            self.assertEqual(login_data['user']['role'], expected_role)
            self.assertEqual(login_data['user']['default_section'], expected_section)
            me_data = self.request('/api/me')[1]
            self.assertEqual(me_data['user']['role'], expected_role)
            for path in allowed:
                status, data = self.request(path)
                self.assertEqual(status, 200, f'{email} should access {path}, got {status}: {data}')
                if email == 'rizky@transitin.id' and path == '/api/dashboard':
                    self.assertNotIn('cctv', data)
            for path in forbidden:
                status, _ = self.request(path)
                self.assertEqual(status, 403, f'{email} should be forbidden on {path}, got {status}')

    def test_registration_validation_and_invitation(self):
        body={'name':'Tester','email':'valid@example.com','password':'Password123',
              'password_confirmation':'Password123','invitation':'INVALID','accept_terms':True}
        self.assertEqual(self.request('/api/register','POST',body)[0],400)
        body['invitation']='TRANSITIN-ADM-2025';body['password_confirmation']='different'
        self.assertEqual(self.request('/api/register','POST',body)[0],400)
        body['password_confirmation']='Password123';body['accept_terms']='true'
        self.assertEqual(self.request('/api/register','POST',body)[0],400)

    def test_dashboard_filters_and_offline_semantics(self):
        self.login()
        today=self.request('/api/dashboard?period=today')[1]
        week=self.request('/api/dashboard?period=7d')[1]
        self.assertNotEqual(today['metrics']['active_users'],week['metrics']['active_users'])
        self.assertEqual(today['cctv'],{'total':4,'online':3})
        offline=next(c for c in self.request('/api/cameras')[1]['items'] if not c['online'])
        self.assertIsNone(offline['people'])
        self.assertEqual(offline['density'],'Tidak tersedia')
        self.assertEqual(self.request('/api/dashboard?period=bad')[0],400)

    def test_schedule_filter_order_and_injection(self):
        self.login()
        rows=self.request('/api/schedules?service=MRT&station=dukuh')[1]['items']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['destination'],'Lebak Bulus')
        self.assertEqual(len(self.request('/api/schedules?q=Unknown')[1]['items']),0)
        self.assertEqual(self.request('/api/schedules?q=%27%20OR%201%3D1--')[1]['items'],[])
        times=[x['departure'] for x in self.request('/api/schedules?order=desc')[1]['items']]
        self.assertEqual(times,sorted(times,reverse=True))

    def test_settings_persist(self):
        self.login()
        status,data=self.request('/api/settings','POST',{'name':'Arya Uji','refresh_seconds':60})
        self.assertEqual(status,200,data)
        user=self.request('/api/me')[1]['user']
        self.assertEqual(user['name'],'Arya Uji')
        self.assertEqual(user['refresh_seconds'],60)
        self.assertEqual(self.request('/api/settings','POST',{'name':'Arya','refresh_seconds':1})[0],400)

    def test_csrf_origin_and_required_header(self):
        body={'email':'admin@transitin.id','password':'sandi123'}
        self.assertEqual(self.request('/api/login','POST',body,{'Origin':'https://attacker.invalid'})[0],403)
        self.assertEqual(self.request('/api/login','POST',body,{'X-TransitIn-Client':''})[0],403)

    def test_expired_session_rejected(self):
        self.login()
        token=self.cookie.split('=',1)[1]
        with connect(self.db_path) as db:
            db.execute('UPDATE sessions SET expires_at=0 WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),))
        self.assertEqual(self.request('/api/dashboard')[0],401)

    def test_vercel_serverless_handler_and_stateless_fallback(self):
        import os
        from http.server import HTTPServer
        from api.index import handler
        serverless_db = Path(self.temp.name) / 'vercel_test.sqlite3'
        original_ctx = handler._ctx
        handler._ctx = type(original_ctx)(serverless_db, allow_same_host=True)
        srv = HTTPServer(('127.0.0.1', 0), handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        prev_vercel = os.environ.get('VERCEL')
        os.environ['VERCEL'] = '1'
        try:
            port = srv.server_port
            conn = http.client.HTTPConnection('127.0.0.1', port)
            conn.request('POST', '/api/login', json.dumps({'email':'dafa@transitin.id','password':'sandi123'}), {
                'Content-Type': 'application/json',
                'X-TransitIn-Client': 'web',
                'Host': 'komputasi-awan-drab.vercel.app',
                'Origin': 'https://komputasi-awan-drab.vercel.app',
                'X-Forwarded-Proto': 'https',
            })
            res = conn.getresponse()
            res.read()
            self.assertEqual(res.status, 200)
            cookie_hdr = res.getheader('Set-Cookie')
            self.assertIn('Secure', cookie_hdr)
            cookie = cookie_hdr.split(';')[0]
            conn.close()

            # Simulate cold-start / different container by clearing sessions table
            with connect(serverless_db) as db:
                db.execute('DELETE FROM sessions')

            conn = http.client.HTTPConnection('127.0.0.1', port)
            conn.request('GET', '/api/schedules', headers={'Cookie': cookie})
            res = conn.getresponse()
            self.assertEqual(res.status, 200)
            res.read()
            conn.close()

            conn = http.client.HTTPConnection('127.0.0.1', port)
            conn.request('GET', '/api/cameras', headers={'Cookie': cookie})
            res = conn.getresponse()
            self.assertEqual(res.status, 403)
            res.read()
            conn.close()
        finally:
            if prev_vercel is None:
                os.environ.pop('VERCEL', None)
            else:
                os.environ['VERCEL'] = prev_vercel
            handler._ctx = original_ctx
            srv.shutdown()
            srv.server_close()


if __name__=='__main__':
    unittest.main(verbosity=2)
