"""Persistent accounts + reproducible transport fixtures, all in SQLite.

Demo passenger analytics are separate from real administrator accounts.
No CCTV feed, passenger tracking, or external API is connected.
"""
import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = (Path('/tmp/transitin.sqlite3') if os.getenv('VERCEL')
              else Path(__file__).parent / 'data' / 'transitin.sqlite3')
DEMO_EMAIL = 'admin@transitin.id'
DEMO_PASSWORD = 'sandi123'
DEMO_INVITATION = 'TRANSITIN-ADM-2025'
DEFAULT_REGISTER_ROLE = 'operator_jadwal'

ROLES = {
    'administrator': {
        'label': 'Administrator',
        'default_section': 'overview',
        'permissions': ['overview', 'activity', 'cameras', 'map', 'schedules'],
    },
    'analis_pengguna': {
        'label': 'Analis Pengguna',
        'default_section': 'activity',
        'permissions': ['activity'],
    },
    'operator_stasiun': {
        'label': 'Operator Pemantauan Stasiun',
        'default_section': 'cameras',
        'permissions': ['cameras', 'map'],
    },
    'operator_jadwal': {
        'label': 'Operator Jadwal Kereta',
        'default_section': 'schedules',
        'permissions': ['schedules'],
    },
}

TEAM_ACCOUNTS = [
    ('Mochammad Kresna Satriawansyah', DEMO_EMAIL, '103012430030', 'administrator'),
    ('Rizky Febriyanto', 'rizky@transitin.id', '103012400173', 'analis_pengguna'),
    ('Muhammad Husni Naufal Kurniawan', 'husni@transitin.id', '103012400034', 'operator_stasiun'),
    ('Dafa Izul Haq', 'dafa@transitin.id', '103012400316', 'operator_jadwal'),
]


def user_profile(row):
    role_key = row['role'] if row['role'] in ROLES else DEFAULT_REGISTER_ROLE
    meta = ROLES[role_key]
    return {
        'id': row['id'],
        'name': row['name'],
        'email': row['email'],
        'nim': row['nim'] or '',
        'role': role_key,
        'role_label': meta['label'],
        'default_section': meta['default_section'],
        'permissions': list(meta['permissions']),
        'refresh_seconds': row['refresh_seconds'],
    }


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000)
    return f'pbkdf2_sha256$600000${salt}${digest.hex()}'


def check_password(password, stored):
    _, iterations, salt, expected = stored.split('$')
    actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(actual.hex(), expected)


@contextmanager
def connect(path):
    con = sqlite3.connect(str(path), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        with con:
            yield con
    finally:
        con.close()


def initialize(path=DEFAULT_DB):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS admins (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
          password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'operator_jadwal',
          nim TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          refresh_seconds INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, admin_id INTEGER NOT NULL REFERENCES admins(id),
          expires_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS invitations (
          code TEXT PRIMARY KEY, remaining_uses INTEGER NOT NULL,
          expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS stations (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, service TEXT NOT NULL,
          map_x INTEGER NOT NULL, map_y INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cameras (
          id TEXT PRIMARY KEY, station_id TEXT NOT NULL REFERENCES stations(id),
          area TEXT NOT NULL, people INTEGER, online INTEGER NOT NULL,
          age_seconds INTEGER NOT NULL, threshold_low INTEGER NOT NULL DEFAULT 40,
          threshold_high INTEGER NOT NULL DEFAULT 75, image TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS schedules (
          id INTEGER PRIMARY KEY, service TEXT NOT NULL,
          station_id TEXT NOT NULL REFERENCES stations(id), destination TEXT NOT NULL,
          departure TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Terjadwal'
        );
        CREATE TABLE IF NOT EXISTS analytics (
          period TEXT PRIMARY KEY, total_accounts INTEGER NOT NULL,
          active_users INTEGER NOT NULL, online_users INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS activity (
          period TEXT NOT NULL REFERENCES analytics(period), hour TEXT NOT NULL,
          users INTEGER NOT NULL, PRIMARY KEY(period,hour)
        );
        ''')
        cols = {row['name'] for row in db.execute('PRAGMA table_info(admins)')}
        if 'role' not in cols:
            db.execute("ALTER TABLE admins ADD COLUMN role TEXT NOT NULL DEFAULT 'operator_jadwal'")
        if 'nim' not in cols:
            db.execute("ALTER TABLE admins ADD COLUMN nim TEXT NOT NULL DEFAULT ''")
        for member_name, email, nim, role in TEAM_ACCOUNTS:
            existing = db.execute('SELECT id, nim FROM admins WHERE email=?', (email,)).fetchone()
            if not existing:
                db.execute('INSERT INTO admins(name,email,password_hash,role,nim) VALUES (?,?,?,?,?)',
                           (member_name, email, hash_password(DEMO_PASSWORD), role, nim))
            elif not existing['nim']:
                db.execute('UPDATE admins SET name=?, role=?, nim=? WHERE id=?',
                           (member_name, role, nim, existing['id']))
        # Reusable classroom invitation; server validates usage and expiry atomically.
        expires = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
        db.execute('INSERT OR IGNORE INTO invitations VALUES (?,?,?)',
                   (os.getenv('TRANSITIN_INVITATION', DEMO_INVITATION), 100, expires))
        stations = [
            ('dukuh','Dukuh Atas','MRT / LRT',390,205),
            ('manggarai','Manggarai','KRL',570,205),
            ('sudirman','Sudirman','KRL',335,247),
            ('tanah','Tanah Abang','KRL',185,305),
            ('hi','Bundaran HI','MRT',300,90),
            ('juanda','Juanda','KRL',430,70),
        ]
        db.executemany('INSERT OR IGNORE INTO stations VALUES (?,?,?,?,?)', stations)
        cameras = [
            ('CAM-01','dukuh','Peron 1 (arah Lebak Bulus)',42,1,60,40,75,'station-simulation.png'),
            ('CAM-04','manggarai','Peron 3 (lintas Bogor)',96,1,30,40,75,'station-simulation.png'),
            ('CAM-02','sudirman','Hall barat (tap gate)',18,1,120,40,75,'station-simulation.png'),
            ('CAM-08','tanah','Peron 5',None,0,2700,40,75,''),
        ]
        db.executemany('INSERT OR IGNORE INTO cameras VALUES (?,?,?,?,?,?,?,?,?)', cameras)
        schedules = [
            (1,'KRL','manggarai','Bogor','14:40','Terjadwal'),
            (2,'KRL','sudirman','Tanah Abang','14:45','Terjadwal'),
            (3,'MRT','dukuh','Lebak Bulus','14:50','Terjadwal'),
            (4,'KRL','juanda','Jakarta Kota','14:55','Terjadwal'),
            (5,'LRT','dukuh','Harjamukti','15:02','Terjadwal'),
            (6,'MRT','hi','Lebak Bulus','15:10','Terjadwal'),
            (7,'KRL','tanah','Rangkasbitung','15:15','Terjadwal'),
        ]
        db.executemany('INSERT OR IGNORE INTO schedules VALUES (?,?,?,?,?,?)', schedules)
        analytics = [('today',12480,1284,186),('yesterday',12452,1183,186),
                     ('7d',12480,5840,186),('30d',12480,10260,186)]
        db.executemany('INSERT OR IGNORE INTO analytics VALUES (?,?,?,?)', analytics)
        points = [340,405,535,780,1140,1250,960,450,390,740,1120,1200,1150,980,770,650,480,350]
        for period, scale in [('today',1),('yesterday',0.92),('7d',3.5),('30d',6.5)]:
            db.executemany('INSERT OR IGNORE INTO activity VALUES (?,?,?)',
                [(period,f'{hour:02}:00',int(points[hour-4]*scale)) for hour in range(4,22)])


def camera_dict(row, observed_at):
    item = dict(row)
    item['online'] = bool(item['online'])
    item['stale'] = not item['online'] or item['age_seconds'] > 300
    item['density'] = ('Tidak tersedia' if item['stale'] or item['people'] is None else
                       'Rendah' if item['people'] < item['threshold_low'] else
                       'Sedang' if item['people'] <= item['threshold_high'] else 'Padat')
    item['updated_at'] = (observed_at - timedelta(seconds=item['age_seconds'])).isoformat()
    item['sample'] = True
    return item
