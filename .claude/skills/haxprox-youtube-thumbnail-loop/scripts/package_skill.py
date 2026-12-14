"""Build the portable ZIP from the validated inventory, not the working directory."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from validate_package import ROOT, inventory_paths, read_inventory, validate


def write_archive(root, target, inventory_data):
    items = json.loads(inventory_data)['files']
    files = inventory_paths(root, (item['path'] for item in items))
    target.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation must fail before cleanup: never remove an existing export.
    archive = zipfile.ZipFile(target, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6)
    try:
        with archive:
            archive.writestr(root.name + '/assets/inventory.json', inventory_data)
            for path, item in zip(files, items):
                data = path.read_bytes()
                if len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']:
                    raise ValueError('Resource changed during packaging: ' + item['path'])
                archive.writestr(root.name + '/' + item['path'], data)
        with zipfile.ZipFile(target) as check:
            if check.testzip() is not None:
                raise ValueError('Archive integrity failure')
    except BaseException:
        target.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    target = args.out.resolve()
    if target.is_relative_to(ROOT):
        parser.error('Write the archive outside the skill folder to avoid self-inclusion.')
    try:
        inventory_data = read_inventory()
        result = validate(check_hashes=True, inventory_data=inventory_data)
        if result['status'] != 'pass':
            parser.error(str(result['errors']))
        write_archive(ROOT, target, inventory_data)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print('Archive created:', target.name, '| bytes:', target.stat().st_size)
