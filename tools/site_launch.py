import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_store
from tv_gateway import gate_value


def main():
    private = site_store.DEFAULT_DB.parent
    db = site_store.database_path()
    if db.resolve() == site_store.DEFAULT_DB.resolve() and not db.exists() and ((private / 'admin-verifier.txt').exists() or (private / 'tv-accounts.json').exists() or os.environ.get('LUNARIA_TV_ACCOUNTS_FILE')):
        raise SystemExit('Existing accounts found. Run the migration preflight and apply before starting the unified site.')
    path = Path(os.environ.get('LUNARIA_TV_GATE_KEY_FILE', private / 'tv-gate.key')).expanduser().resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, 'w', encoding='ascii') as file:
            file.write(secrets.token_hex(32) + '\n')
    if not gate_value(path):
        raise SystemExit('The TV gateway key file is invalid. No key was overwritten.')


if __name__ == '__main__':
    main()
