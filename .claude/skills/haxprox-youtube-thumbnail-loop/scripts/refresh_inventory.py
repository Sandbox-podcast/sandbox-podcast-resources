"""Refresh portable hashes without importing new working files implicitly."""
import argparse
import hashlib
import json

from validate_package import ROOT, TEXT_EXTENSIONS, inventory_paths, read_inventory


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--normalize-text', action='store_true', help='Use LF line endings for portable Git hashes.')
    parser.add_argument('--date', help='Optional explicit date for this package revision.')
    parser.add_argument('--add', action='append', default=[], metavar='PATH', help='Include a reviewed relative path.')
    parser.add_argument('--remove', action='append', default=[], metavar='PATH', help='Forget a path without deleting it.')
    args = parser.parse_args()
    try:
        inventory = json.loads(read_inventory())
        names = [entry['path'] for entry in inventory['files']]
        for name in args.remove:
            names.remove(name)
        paths = inventory_paths(ROOT, sorted(names + args.add))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))

    files = []
    for path in paths:
        if args.normalize_text and path.suffix in TEXT_EXTENSIONS:
            text = path.read_text(encoding='utf-8-sig')
            path.write_text(text, encoding='utf-8', newline='\n')
        files.append({'path':path.relative_to(ROOT).as_posix(), 'bytes':path.stat().st_size,
                      'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    inventory['files'] = files
    if args.date:
        inventory['date'] = args.date
    target = ROOT / 'assets/inventory.json'
    target.write_text(json.dumps(inventory, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')
    print('Inventory refreshed:', len(files), 'files')
