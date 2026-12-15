"""Copy the shared Lunaria render assets to the standalone web apps."""
import argparse
from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--aihot', type=Path, help='Optional AIHOT checkout root')
args = parser.parse_args()

public_dirs = [
    root / 'apps/LibreTV/public',
]
if args.aihot:
    if not (args.aihot / 'apps/web/vite.config.ts').is_file():
        parser.error('--aihot must point to the AIHOT checkout root')
    public_dirs.append(args.aihot / 'apps/web/public')

for public_dir in public_dirs:
    dest = public_dir / 'lunaria'
    dest.mkdir(parents=True, exist_ok=True)
    for name in ('night-room.css', 'splash.js', 'splash-shaders.js'):
        copyfile(root / 'shared/ui' / name, dest / name)
    print(dest)
