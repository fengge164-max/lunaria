"""Vendor React Bits Grainient at a fixed commit; replace only React lifecycle glue."""
from pathlib import Path
from urllib.request import urlopen

REV = '249231e58bac4a16e209634509ace340beab6e6e'
BASE = f'https://raw.githubusercontent.com/DavidHDev/react-bits/{REV}/'

def fetch(path):
    with urlopen(BASE + path, timeout=30) as response:
        return response.read().decode().replace('\r\n', '\n')

source = fetch('src/content/Backgrounds/Grainient/Grainient.jsx')
license_text = fetch('LICENSE.md')
shaders = source[source.index('const MAX_COLORS'):source.index('const Grainient =')]
params = source[source.index('  colors = DEFAULT_COLORS'):source.index('  className =')]
settings = source[source.index('  const palette = (Array.isArray(colors)'):source.index('  const settingsRef')]
body = source[source.index("    const gl = canvas?.getContext"):source.index('  }, []);')]
body = body.replace('settingsRef.current', 'settings').replace('    wakeRef.current = wake;', '').replace('      wakeRef.current = null;', '')
output = f'/* React Bits Grainient, {REV}. DOM mount for Lunaria.\n{license_text}\n*/\n' + shaders + 'function mount(container, canvas, {\n' + params + '} = {}) {\n' + settings + body + '\n}\nconst container = document.querySelector("#grainient");\nmount(container, container.querySelector("canvas"));\n'
assert not any(token in output for token in ('useEffect(', 'useRef(', 'Ref.current'))
(Path(__file__).resolve().parents[1] / 'shared/ui/grainient.js').write_text(output, encoding='utf-8')
