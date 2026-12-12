from flask import Flask, render_template, request, jsonify, session
from pathlib import Path
import sqlite3, json, os, time

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'change-this-secret-in-render')
BASE = Path(__file__).resolve().parent
DB = Path(os.environ.get('DATABASE_PATH', str(BASE / 'game_data.db')))
DATA = json.loads((BASE / 'static' / 'manifest.json').read_text(encoding='utf-8'))
GUEST = 'אורח'


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute('''CREATE TABLE IF NOT EXISTS players(
        id INTEGER PRIMARY KEY, nickname TEXT NOT NULL, level TEXT, animal TEXT,
        questions INTEGER DEFAULT 0, correct INTEGER DEFAULT 0,
        started REAL, finished REAL, created TEXT DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS answers(
        id INTEGER PRIMARY KEY, player_id INTEGER, question TEXT, answer TEXT,
        correct INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS profiles(
        username TEXT PRIMARY KEY, profile_animal TEXT DEFAULT '', created TEXT DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS collected_animals(
        id INTEGER PRIMARY KEY, username TEXT NOT NULL, animal_name TEXT NOT NULL,
        level TEXT NOT NULL, image TEXT NOT NULL, collected_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(username, animal_name))''')
    c.commit()
    return c


@app.get('/')
def home():
    return render_template('index.html')


@app.get('/api/data')
def data():
    return jsonify(DATA)


@app.post('/api/start')
def start():
    body = request.get_json(force=True)
    nickname = (body.get('nickname') or GUEST).strip()[:40] or GUEST
    level = body.get('level')
    if level not in DATA['levels']:
        return jsonify(error='רמה לא תקינה'), 400
    c = db()
    cur = c.execute('INSERT INTO players(nickname,level,started) VALUES(?,?,?)', (nickname, level, time.time()))
    pid = cur.lastrowid
    if nickname != GUEST:
        c.execute('INSERT OR IGNORE INTO profiles(username) VALUES(?)', (nickname,))
    c.commit(); c.close()
    session['player_id'] = pid
    session['nickname'] = nickname
    session['level'] = level
    return jsonify(player_id=pid)


@app.post('/api/answer')
def answer():
    body = request.get_json(force=True)
    pid = session.get('player_id')
    if not pid:
        return jsonify(error='צריך להתחיל משחק'), 401
    c = db()
    row = c.execute('SELECT level FROM players WHERE id=?', (pid,)).fetchone()
    if not row:
        c.close(); return jsonify(error='משחק לא נמצא'), 404
    ok = str(body.get('answer', '')).strip() == str(body.get('correct', ''))
    c.execute('INSERT INTO answers(player_id,question,answer,correct) VALUES(?,?,?,?)',
              (pid, str(body.get('question', '')), str(body.get('answer', '')), int(ok)))
    c.execute('UPDATE players SET questions=questions+1, correct=correct+? WHERE id=?', (int(ok), pid))
    c.commit(); c.close()
    return jsonify(correct=ok)


@app.post('/api/finish')
def finish():
    pid = session.get('player_id')
    body = request.get_json(silent=True) or {}
    if not pid:
        return jsonify(error='אין משחק פעיל'), 401
    nickname = session.get('nickname', GUEST)
    animal_name = str(body.get('animal_name', ''))[:80]
    image = str(body.get('image', ''))[:120]
    level = session.get('level', '')
    c = db()
    c.execute('UPDATE players SET finished=?, animal=? WHERE id=?', (time.time(), animal_name, pid))
    collected = False
    if nickname != GUEST and animal_name and image.startswith(('easy_', 'medium_', 'hard_')) and image.endswith('.png'):
        cur = c.execute('INSERT OR IGNORE INTO collected_animals(username,animal_name,level,image) VALUES(?,?,?,?)',
                        (nickname, animal_name, level, image))
        collected = cur.rowcount > 0
    c.commit(); c.close()
    return jsonify(ok=True, collected=collected, guest=(nickname == GUEST))


@app.get('/api/collection')
def collection():
    username = session.get('nickname', GUEST)
    if username == GUEST:
        return jsonify(guest=True, animals=[], profile_image='')
    c = db()
    p = c.execute('SELECT profile_animal FROM profiles WHERE username=?', (username,)).fetchone()
    rows = c.execute('SELECT animal_name,level,image,collected_at FROM collected_animals WHERE username=? ORDER BY id DESC', (username,)).fetchall()
    c.close()
    return jsonify(guest=False, animals=[dict(r) for r in rows], profile_image=(p['profile_animal'] if p else ''))


@app.post('/api/profile/select')
def select_profile_animal():
    username = session.get('nickname', GUEST)
    if username == GUEST:
        return jsonify(error='אורח אינו שומר אוסף אישי'), 403
    body = request.get_json(force=True)
    animal_name = str(body.get('animal_name', ''))[:80]
    image = str(body.get('image', ''))[:120]
    c = db()
    owned = c.execute('SELECT 1 FROM collected_animals WHERE username=? AND animal_name=? AND image=?',
                      (username, animal_name, image)).fetchone()
    if not owned:
        c.close(); return jsonify(error='אפשר לבחור רק חיה שכבר נאספה'), 403
    c.execute('UPDATE profiles SET profile_animal=? WHERE username=?', (image, username))
    c.commit(); c.close()
    return jsonify(ok=True)


@app.get('/admin')
def admin():
    key = request.args.get('key', '')
    expected = os.environ.get('ADMIN_KEY')
    if not expected or key != expected:
        return 'עמוד מנהל מוגן. יש להגדיר ADMIN_KEY בהגדרות השירות.', 403
    c = db()
    rows = c.execute('SELECT id,nickname,level,animal,questions,correct,created,started,finished FROM players ORDER BY id DESC').fetchall()
    profiles = c.execute('SELECT username, COUNT(collected_animals.id) AS collected FROM profiles LEFT JOIN collected_animals ON profiles.username=collected_animals.username GROUP BY username ORDER BY username').fetchall()
    c.close()
    return render_template('admin.html', rows=rows, profiles=profiles)


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
