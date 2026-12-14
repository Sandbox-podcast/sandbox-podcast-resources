"""Check the bundled files and relative links, independently of the current directory."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
TEXT_EXTENSIONS = {'.md', '.json', '.py', '.txt', '.csv', '.html', '.yaml', '.yml'}
HOST_PATH = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:[/\\]|file:[/]{2}|/(?:Users|home|mnt|workspace)/')


def inventory_paths(root, names):
    """Resolve the explicit portable set, never local files found alongside it."""
    seen = {'assets/inventory.json'}
    paths = []
    for name in names:
        relative = Path(name)
        parts = relative.parts
        if (not parts or relative.anchor or relative.as_posix() != name
                or '\\' in name or ':' in name or name.casefold() in seen
                or any(part.startswith('.') or part in {
                    '__pycache__', 'renders', 'proof', 'analysis', 'output', 'outputs', 'dist'
                } for part in parts)):
            raise ValueError('Invalid or duplicate inventory path: ' + name)
        seen.add(name.casefold())
        if relative.suffix.lower() not in TEXT_EXTENSIONS and not (
                relative.suffix.lower() in {'.png', '.jpg', '.webp'}
                and parts[0] == 'assets' and len(parts) >= 3
                and parts[1] in {'identity', 'examples', 'corpus'}):
            raise ValueError('Unsupported portable file: ' + name)
        path = root / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError('Missing or linked resource: ' + name)
        paths.append(path)
    return paths


def check_root_paths(data, included, errors):
    if isinstance(data, dict):
        for item in data.values():
            check_root_paths(item, included, errors)
    elif isinstance(data, list):
        for item in data:
            check_root_paths(item, included, errors)
    elif isinstance(data, str) and data.startswith('assets/') and '\n' not in data:
        if (ROOT / data).resolve() not in included:
            errors.append('Resource outside inventory: ' + data)


class LocalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attributes):
        self.links.extend(v for k, v in attributes if k in {'src', 'href'} and v)


def read_inventory():
    path = ROOT / 'assets/inventory.json'
    if path.resolve() != path or not path.is_file():
        raise ValueError('Missing or linked assets/inventory.json')
    return path.read_bytes()


def validate(check_hashes=False, *, inventory_data=None):
    from PIL import Image

    errors = []
    inventory = json.loads(read_inventory() if inventory_data is None else inventory_data)
    files = inventory_paths(ROOT, (item['path'] for item in inventory['files']))
    for path, item in zip(files, inventory['files']):
        if path.stat().st_size != item['bytes']:
            errors.append('Size mismatch: '+item['path'])
        if check_hashes and hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            errors.append('Hash mismatch: '+item['path'])

    included = {*files, ROOT / 'assets/inventory.json'}
    for path in files:
        included.update(parent for parent in path.parents if parent.is_relative_to(ROOT))

    def required(path):
        if path not in included or not path.is_file():
            raise ValueError('Required file outside inventory: ' + path.name)
        return path

    for name in ('SKILL.md', 'requirements.txt', 'scripts/prepare_delivery.py',
                 'scripts/validate_package.py', 'scripts/refresh_inventory.py', 'scripts/package_skill.py'):
        required(ROOT / name)

    for path in files:
        if path.suffix not in TEXT_EXTENSIONS:
            continue
        relative = path.relative_to(ROOT).as_posix()
        content = path.read_text(encoding='utf-8-sig')
        if HOST_PATH.search(content):
            errors.append('Machine-specific path: '+relative)
        if path.suffix == '.json':
            try:
                check_root_paths(json.loads(content), included, errors)
            except json.JSONDecodeError as error:
                errors.append(relative+': '+str(error))
        links = []
        if path.suffix == '.md':
            links = re.findall(r'!?\[[^\]]*\]\(([^)\n]+)\)', content)
        elif path.suffix == '.html':
            parser = LocalLinks()
            parser.feed(content)
            links = parser.links
        for link in links:
            url = urlsplit(link.strip('<>'))
            if url.scheme or not url.path:
                continue
            target = (path.parent / unquote(url.path)).resolve()
            if target not in included:
                errors.append('Broken local link in '+relative+': '+link)

    bank = ROOT / 'assets/identity/lou/portraits'
    manifest = json.loads(required(bank / 'manifest.json').read_text(encoding='utf-8'))
    if len(manifest['assets']) != 40:
        errors.append('Expected 40 portrait entries')
    for item in manifest['assets']:
        path = required(bank / 'png' / item['file'])
        with Image.open(path) as image:
            if list(image.size) != item['dimensions'] or 'A' not in image.getbands():
                errors.append('Portrait dimensions/alpha mismatch: '+item['file'])
        if check_hashes and hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            errors.append('Portrait source hash mismatch: '+item['file'])

    corpus = ROOT / 'assets/corpus/2026-11-01'
    coverage = json.loads(required(corpus / 'coverage.json').read_text(encoding='utf-8'))
    count = 0
    if len(coverage) != 7:
        errors.append('Expected seven channels')
    for channel in coverage:
        channel_manifest = required(corpus / channel['slug'] / 'manifest.json')
        data = json.loads(channel_manifest.read_text(encoding='utf-8'))
        for entry in data['entries']:
            path = corpus / channel['slug'] / entry['image']
            if path not in included or not path.is_file():
                errors.append('Missing corpus image: '+entry['id'])
            elif check_hashes and hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                errors.append('Corpus source hash mismatch: '+entry['id'])
            count += 1
    if count != 1128:
        errors.append('Expected 1128 frozen corpus thumbnails')

    example = ROOT / 'assets/examples/sandbox-equipe-tech-ia/exports'
    for letter in 'ABC':
        path = required(example / (letter+'.jpg'))
        with Image.open(path) as image:
            if image.size != (1280, 720) or path.stat().st_size >= 2000000:
                errors.append('Invalid approved export: '+letter)
        for suffix, expected in [('-320', (320, 180)), ('-160', (160, 90))]:
            with Image.open(required(example / (letter+suffix+'.jpg'))) as image:
                if image.size != expected:
                    errors.append('Invalid approved preview: '+letter+suffix)

    return {'status':'pass' if not errors else 'fail', 'inventory_files':len(inventory['files']),
            'portraits':len(manifest['assets']), 'channels':len(coverage), 'corpus_images':count,
            'hashes_checked':check_hashes, 'errors':sorted(set(errors))}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--hashes', action='store_true')
    options = parser.parse_args()
    try:
        result = validate(options.hashes)
    except (ValueError, OSError, KeyError, TypeError) as error:
        result = {'status':'fail', 'errors':[str(error)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result['status'] == 'pass' else 1)
