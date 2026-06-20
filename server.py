#!/usr/bin/env python3
import sqlite3
import json
import os
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pigeon.db')


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS owners (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nickname TEXT NOT NULL,
        phone TEXT NOT NULL,
        address TEXT NOT NULL
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS pigeons (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ring_number TEXT NOT NULL UNIQUE,
        gender TEXT NOT NULL CHECK(gender IN ('雄', '雌')),
        plumage TEXT NOT NULL CHECK(plumage IN ('灰', '白', '花', '黑', '绛')),
        birth_year INTEGER NOT NULL,
        owner_id INTEGER NOT NULL,
        FOREIGN KEY (owner_id) REFERENCES owners(id) ON DELETE CASCADE
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS races (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        release_date TEXT NOT NULL,
        release_location TEXT NOT NULL,
        distance_km INTEGER NOT NULL CHECK(distance_km > 0),
        status TEXT NOT NULL CHECK(status IN ('报名中', '已放飞', '已结束')) DEFAULT '报名中'
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS registrations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pigeon_id INTEGER NOT NULL,
        race_id INTEGER NOT NULL,
        FOREIGN KEY (pigeon_id) REFERENCES pigeons(id) ON DELETE CASCADE,
        FOREIGN KEY (race_id) REFERENCES races(id) ON DELETE CASCADE,
        UNIQUE(pigeon_id, race_id)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        registration_id INTEGER NOT NULL UNIQUE,
        homing_time_seconds INTEGER NOT NULL CHECK(homing_time_seconds > 0),
        speed_m_per_min REAL NOT NULL,
        FOREIGN KEY (registration_id) REFERENCES registrations(id) ON DELETE CASCADE
    )''')
    conn.commit()
    conn.close()


def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d


def query_db(query, args=(), one=False, commit=False):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = dict_factory
    conn.execute('PRAGMA foreign_keys = ON')
    c = conn.cursor()
    try:
        c.execute(query, args)
        if commit:
            conn.commit()
            if 'INSERT' in query.upper():
                return c.lastrowid
            return c.rowcount
        rv = c.fetchall()
        return (rv[0] if rv else None) if one else rv
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise ValueError(str(e))
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path):
        if not os.path.exists(path):
            self._send_json({'error': 'Not Found'}, 404)
            return
        with open(path, 'rb') as f:
            content = f.read()
        ext = os.path.splitext(path)[1]
        ctype = 'text/html; charset=utf-8'
        if ext == '.css':
            ctype = 'text/css; charset=utf-8'
        elif ext == '.js':
            ctype = 'application/javascript; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_body(self):
        length = int(self.headers.get('Content-Length', 0))
        return json.loads(self.rfile.read(length).decode('utf-8')) if length > 0 else {}

    def do_OPTIONS(self):
        self._send_json({})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == '/' or path == '/index.html':
            self._send_file(os.path.join(os.path.dirname(__file__), 'index.html'))
            return
        if path == '/style.css':
            self._send_file(os.path.join(os.path.dirname(__file__), 'style.css'))
            return

        try:
            if path == '/api/owners':
                owners = query_db('SELECT * FROM owners ORDER BY id DESC')
                self._send_json(owners)
            elif path.startswith('/api/pigeons'):
                pigeons = query_db('''
                    SELECT p.*, o.nickname as owner_name 
                    FROM pigeons p 
                    LEFT JOIN owners o ON p.owner_id = o.id 
                    ORDER BY p.id DESC
                ''')
                self._send_json(pigeons)
            elif path == '/api/races':
                races = query_db('SELECT * FROM races ORDER BY id DESC')
                self._send_json(races)
            elif path.startswith('/api/races/') and path.endswith('/registrations'):
                race_id = int(path.split('/')[3])
                regs = query_db('''
                    SELECT r.*, p.ring_number, p.gender, p.plumage, 
                           o.nickname as owner_name, o.phone
                    FROM registrations r
                    JOIN pigeons p ON r.pigeon_id = p.id
                    JOIN owners o ON p.owner_id = o.id
                    WHERE r.race_id = ?
                    ORDER BY r.id DESC
                ''', (race_id,))
                self._send_json(regs)
            elif path.startswith('/api/races/') and path.endswith('/results'):
                race_id = int(path.split('/')[3])
                results = query_db('''
                    SELECT r.*, reg.pigeon_id, p.ring_number, p.gender, p.plumage,
                           o.nickname as owner_name, o.phone
                    FROM results r
                    JOIN registrations reg ON r.registration_id = reg.id
                    JOIN pigeons p ON reg.pigeon_id = p.id
                    JOIN owners o ON p.owner_id = o.id
                    WHERE reg.race_id = ?
                    ORDER BY r.speed_m_per_min DESC
                ''', (race_id,))
                for i, res in enumerate(results):
                    res['rank'] = i + 1
                self._send_json(results)
            else:
                self._send_json({'error': 'Invalid endpoint'}, 404)
        except Exception as e:
            self._send_json({'error': str(e)}, 400)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            data = self._read_body()

            if path == '/api/owners':
                if not all(k in data for k in ('nickname', 'phone', 'address')):
                    raise ValueError('缺少必填字段')
                oid = query_db(
                    'INSERT INTO owners (nickname, phone, address) VALUES (?, ?, ?)',
                    (data['nickname'], data['phone'], data['address']),
                    commit=True
                )
                self._send_json({'id': oid, 'message': '添加成功'})

            elif path == '/api/pigeons':
                required = ['ring_number', 'gender', 'plumage', 'birth_year', 'owner_id']
                if not all(k in data for k in required):
                    raise ValueError('缺少必填字段')
                if data['gender'] not in ('雄', '雌'):
                    raise ValueError('性别必须为"雄"或"雌"')
                if data['plumage'] not in ('灰', '白', '花', '黑', '绛'):
                    raise ValueError('羽色必须为"灰"、"白"、"花"、"黑"或"绛"')
                pid = query_db(
                    'INSERT INTO pigeons (ring_number, gender, plumage, birth_year, owner_id) VALUES (?, ?, ?, ?, ?)',
                    (data['ring_number'], data['gender'], data['plumage'],
                     int(data['birth_year']), int(data['owner_id'])),
                    commit=True
                )
                self._send_json({'id': pid, 'message': '添加成功'})

            elif path == '/api/races':
                required = ['name', 'release_date', 'release_location', 'distance_km']
                if not all(k in data for k in required):
                    raise ValueError('缺少必填字段')
                rid = query_db(
                    'INSERT INTO races (name, release_date, release_location, distance_km) VALUES (?, ?, ?, ?)',
                    (data['name'], data['release_date'], data['release_location'],
                     int(data['distance_km'])),
                    commit=True
                )
                self._send_json({'id': rid, 'message': '添加成功'})

            elif path.startswith('/api/races/') and path.endswith('/registrations'):
                race_id = int(path.split('/')[3])
                if 'pigeon_id' not in data:
                    raise ValueError('缺少必填字段 pigeon_id')
                race = query_db('SELECT * FROM races WHERE id = ?', (race_id,), one=True)
                if not race:
                    raise ValueError('赛事不存在')
                if race['status'] != '报名中':
                    raise ValueError('只有报名中状态的赛事才能报名')
                rid = query_db(
                    'INSERT INTO registrations (pigeon_id, race_id) VALUES (?, ?)',
                    (int(data['pigeon_id']), race_id),
                    commit=True
                )
                self._send_json({'id': rid, 'message': '报名成功'})

            elif path.startswith('/api/races/') and path.endswith('/results'):
                race_id = int(path.split('/')[3])
                required = ['registration_id', 'homing_time_seconds']
                if not all(k in data for k in required):
                    raise ValueError('缺少必填字段')
                race = query_db('SELECT * FROM races WHERE id = ?', (race_id,), one=True)
                if not race:
                    raise ValueError('赛事不存在')
                if race['status'] != '已结束':
                    raise ValueError('只有已结束的赛事才能录入成绩')
                reg = query_db('''
                    SELECT r.*, rc.distance_km 
                    FROM registrations r
                    JOIN races rc ON r.race_id = rc.id
                    WHERE r.id = ? AND r.race_id = ?
                ''', (int(data['registration_id']), race_id), one=True)
                if not reg:
                    raise ValueError('该报名记录不存在')
                time_sec = int(data['homing_time_seconds'])
                if time_sec <= 0:
                    raise ValueError('归巢时间必须大于0')
                speed = (reg['distance_km'] * 1000) / (time_sec / 60)
                rid = query_db(
                    'INSERT INTO results (registration_id, homing_time_seconds, speed_m_per_min) VALUES (?, ?, ?)',
                    (int(data['registration_id']), time_sec, round(speed, 2)),
                    commit=True
                )
                self._send_json({'id': rid, 'speed_m_per_min': round(speed, 2), 'message': '成绩录入成功'})

            else:
                self._send_json({'error': 'Invalid endpoint'}, 404)
        except ValueError as e:
            self._send_json({'error': str(e)}, 400)
        except Exception as e:
            self._send_json({'error': str(e)}, 500)

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            data = self._read_body()
            parts = path.split('/')

            if path.startswith('/api/owners/') and len(parts) == 4:
                oid = int(parts[3])
                if not all(k in data for k in ('nickname', 'phone', 'address')):
                    raise ValueError('缺少必填字段')
                rows = query_db(
                    'UPDATE owners SET nickname = ?, phone = ?, address = ? WHERE id = ?',
                    (data['nickname'], data['phone'], data['address'], oid),
                    commit=True
                )
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '更新成功'})

            elif path.startswith('/api/pigeons/') and len(parts) == 4:
                pid = int(parts[3])
                required = ['ring_number', 'gender', 'plumage', 'birth_year', 'owner_id']
                if not all(k in data for k in required):
                    raise ValueError('缺少必填字段')
                if data['gender'] not in ('雄', '雌'):
                    raise ValueError('性别必须为"雄"或"雌"')
                if data['plumage'] not in ('灰', '白', '花', '黑', '绛'):
                    raise ValueError('羽色必须为"灰"、"白"、"花"、"黑"或"绛"')
                rows = query_db(
                    'UPDATE pigeons SET ring_number = ?, gender = ?, plumage = ?, birth_year = ?, owner_id = ? WHERE id = ?',
                    (data['ring_number'], data['gender'], data['plumage'],
                     int(data['birth_year']), int(data['owner_id']), pid),
                    commit=True
                )
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '更新成功'})

            elif path.startswith('/api/races/') and len(parts) == 4:
                rid = int(parts[3])
                required = ['name', 'release_date', 'release_location', 'distance_km', 'status']
                if not all(k in data for k in required):
                    raise ValueError('缺少必填字段')
                rows = query_db(
                    'UPDATE races SET name = ?, release_date = ?, release_location = ?, distance_km = ?, status = ? WHERE id = ?',
                    (data['name'], data['release_date'], data['release_location'],
                     int(data['distance_km']), data['status'], rid),
                    commit=True
                )
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '更新成功'})

            else:
                self._send_json({'error': 'Invalid endpoint'}, 404)
        except ValueError as e:
            self._send_json({'error': str(e)}, 400)
        except Exception as e:
            self._send_json({'error': str(e)}, 500)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        parts = path.split('/')

        try:
            if path.startswith('/api/owners/') and len(parts) == 4:
                oid = int(parts[3])
                rows = query_db('DELETE FROM owners WHERE id = ?', (oid,), commit=True)
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '删除成功'})

            elif path.startswith('/api/pigeons/') and len(parts) == 4:
                pid = int(parts[3])
                rows = query_db('DELETE FROM pigeons WHERE id = ?', (pid,), commit=True)
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '删除成功'})

            elif path.startswith('/api/races/') and len(parts) == 4:
                rid = int(parts[3])
                rows = query_db('DELETE FROM races WHERE id = ?', (rid,), commit=True)
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '删除成功'})

            elif path.startswith('/api/registrations/') and len(parts) == 4:
                rid = int(parts[3])
                rows = query_db('DELETE FROM registrations WHERE id = ?', (rid,), commit=True)
                if rows == 0:
                    raise ValueError('记录不存在')
                self._send_json({'message': '取消报名成功'})

            else:
                self._send_json({'error': 'Invalid endpoint'}, 404)
        except ValueError as e:
            self._send_json({'error': str(e)}, 400)
        except Exception as e:
            self._send_json({'error': str(e)}, 500)

    def log_message(self, format, *args):
        pass


if __name__ == '__main__':
    init_db()
    server = HTTPServer(('localhost', 7193), Handler)
    print('赛鸽管理系统已启动: http://localhost:7193')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n服务器已停止')
        server.server_close()
