from time import time

from site_store import connect

PAGE_SIZE = 20
MAX_ID = (1 << 63) - 1


def identifier(value):
    if type(value) is int and 0 < value <= MAX_ID:
        return value
    raise ValueError('无效的留言编号。')


def add_comment(db, user_id, body, reply_to_id=None):
    if not isinstance(body, str) or not body.strip() or len(body) > 500:
        raise ValueError('请输入 1 至 500 个字符的留言。')
    if reply_to_id is not None:
        identifier(reply_to_id)
    now = int(time())
    with connect(db) as conn:
        conn.execute('BEGIN IMMEDIATE')
        actor = conn.execute('SELECT status, needs_password_reset, last_comment_at FROM users WHERE id=?', (user_id,)).fetchone()
        if not actor or actor['status'] != 'active' or actor['needs_password_reset']:
            raise ValueError('当前账号不能留言。')
        if actor['last_comment_at'] is not None and now - actor['last_comment_at'] < 10:
            raise ValueError('请间隔 10 秒再发送。')
        root = None
        if reply_to_id is not None:
            target = conn.execute('SELECT id, root_id FROM comments WHERE id=? AND deleted_at IS NULL', (reply_to_id,)).fetchone()
            if not target:
                raise ValueError('这条留言已删除或不存在。')
            root = target['root_id'] or target['id']
        new_id = conn.execute('INSERT INTO comments(author_id,root_id,reply_to_id,body,created_at) VALUES (?,?,?,?,?)',
                              (user_id, root, reply_to_id, body.strip(), now)).lastrowid
        conn.execute('UPDATE users SET last_comment_at=? WHERE id=?', (now, user_id))
    return {'id': new_id, 'root_id': root or new_id}


def _prune(conn, root):
    if not conn.execute('SELECT 1 FROM comments WHERE root_id=? AND deleted_at IS NULL LIMIT 1', (root,)).fetchone():
        conn.execute('DELETE FROM comments WHERE root_id=? AND deleted_at IS NOT NULL', (root,))
        conn.execute('DELETE FROM comments WHERE id=? AND deleted_at IS NOT NULL', (root,))


def _erase(conn, row):
    conn.execute("UPDATE comments SET body='', deleted_at=? WHERE id=?", (int(time()), row['id']))
    _prune(conn, row['root_id'] or row['id'])


def delete_comment(db, comment_id, actor_id, admin=False):
    identifier(comment_id)
    with connect(db) as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM comments WHERE id=? AND deleted_at IS NULL', (comment_id,)).fetchone()
        if not row:
            raise ValueError('这条留言已删除或不存在。')
        if row['author_id'] != actor_id and not admin:
            raise PermissionError('只能删除自己的留言。')
        _erase(conn, row)


def delete_authored(conn, user_id):
    rows = conn.execute('SELECT id,root_id FROM comments WHERE author_id=? AND deleted_at IS NULL', (user_id,)).fetchall()
    conn.execute("UPDATE comments SET body='', deleted_at=? WHERE author_id=? AND deleted_at IS NULL", (int(time()), user_id))
    for root in {row['root_id'] or row['id'] for row in rows}:
        _prune(conn, root)


_JOIN = '''SELECT c.*, u.nickname, u.role, target.id AS target_id,
           target.deleted_at AS target_deleted, tu.nickname AS target_nickname
           FROM comments c LEFT JOIN users u ON u.id=c.author_id
           LEFT JOIN comments target ON target.id=c.reply_to_id
           LEFT JOIN users tu ON tu.id=target.author_id'''


def _public(row):
    deleted = row['deleted_at'] is not None
    return {'id': row['id'], 'author_id': None if deleted else row['author_id'],
            'nickname': None if deleted else (row['nickname'] or '已注销用户'),
            'station': not deleted and row['role'] == 'admin', 'body': None if deleted else row['body'],
            'created_at': row['created_at'], 'deleted': deleted,
            'reply_to_nickname': (('已删除留言' if row['target_deleted'] is not None else row['target_nickname'] or '已注销用户')
                                  if row['target_id'] is not None else None)}


def threads(db, cursor=''):
    args = ()
    boundary = ''
    if cursor:
        try:
            timestamp, comment_id = map(int, cursor.split('.'))
            identifier(comment_id)
            if not 0 <= timestamp <= MAX_ID:
                raise ValueError()
        except (ValueError, AttributeError):
            raise ValueError('留言分页位置无效。') from None
        boundary = ' AND (c.created_at,c.id) < (?,?)'
        args = (timestamp, comment_id)
    with connect(db) as conn:
        conn.execute('BEGIN')
        rows = conn.execute(_JOIN + ' WHERE c.root_id IS NULL' + boundary +
                            ' ORDER BY c.created_at DESC,c.id DESC LIMIT ?', (*args, PAGE_SIZE + 1)).fetchall()
        latest = None if cursor else conn.execute(
            'SELECT c.body, u.nickname FROM comments c LEFT JOIN users u ON u.id=c.author_id '
            'WHERE c.root_id IS NULL AND c.deleted_at IS NULL ORDER BY c.created_at DESC, c.id DESC LIMIT 1'
        ).fetchone()
        page = {row['id']: {**_public(row), 'replies': []} for row in rows[:PAGE_SIZE]}
        if page:
            placeholders = ','.join('?' for _ in page)
            replies = conn.execute(_JOIN + f' WHERE c.root_id IN ({placeholders}) AND c.deleted_at IS NULL ORDER BY c.created_at,c.id', tuple(page))
            for row in replies:
                page[row['root_id']]['replies'].append(_public(row))
    last = rows[PAGE_SIZE - 1] if len(rows) > PAGE_SIZE else None
    return {'threads': list(page.values()), 'next_cursor': f"{last['created_at']}.{last['id']}" if last else None,
            'latest_comment': latest['body'] if latest else None,
            'latest_author': (latest['nickname'] or '已注销用户') if latest else None}
