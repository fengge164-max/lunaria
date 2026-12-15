import getpass
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_auth
import site_store


def main():
    if not sys.stdin.isatty():
        raise SystemExit('请在本机交互终端中运行。')
    db = site_store.database_path()
    legacy = site_store.DEFAULT_DB.with_name('admin-verifier.txt')
    if db.resolve() == site_store.DEFAULT_DB.resolve() and legacy.exists() and not db.exists():
        raise SystemExit('检测到旧管理员，请先完成账号迁移。')
    first = getpass.getpass('设置 admin 密码（6 至 128 个字符，输入不回显）：')
    if first != getpass.getpass('再次输入密码：'):
        raise SystemExit('两次输入不一致，未创建管理员。')
    try:
        site_store.initialize(db)
        site_auth.initialize_admin(db, first)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except (OSError, sqlite3.Error):
        raise SystemExit('无法初始化数据库，请检查私有目录和数据库配置。') from None
    print('管理员已创建。请用 admin 登录小站。')


if __name__ == '__main__':
    main()
