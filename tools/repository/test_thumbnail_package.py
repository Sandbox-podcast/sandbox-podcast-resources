"""Exercise portable packaging with synthetic files only, no media dependencies."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SCRIPTS = (Path(__file__).resolve().parents[2] /
           '.claude/skills/haxprox-youtube-thumbnail-loop/scripts')
with patch.dict(sys.modules), patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    write_archive = runpy.run_path(str(SCRIPTS / 'package_skill.py'))['write_archive']


class PortableArchiveTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / 'skill'
        self.archive = self.root.parent / 'export.zip'
        self.manifest = self.root / 'assets/inventory.json'
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_bytes(b'{"schema":1,"files":[{"path":"SKILL.md"}]}')
        (self.root / 'SKILL.md').write_bytes(b'public')
        (self.root / 'scripts').mkdir()
        for name in ('refresh_inventory.py', 'validate_package.py'):
            shutil.copyfile(SCRIPTS / name, self.root / 'scripts' / name)

    def refresh(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, '-B', self.root / 'scripts/refresh_inventory.py', *args],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        return self.manifest.read_bytes()

    def test_only_reviewed_files_survive_refresh_and_packaging(self):
        notes = self.root / 'notes.md'
        notes.write_bytes(b'private\r\n')
        (self.root / 'rush.mp4').write_bytes(b'not a video')
        (self.root / 'new.md').write_bytes(b'new')
        data = self.refresh('--normalize-text', '--add', 'new.md')
        self.assertEqual(notes.read_bytes(), b'private\r\n')
        write_archive(self.root, self.archive, data)
        with zipfile.ZipFile(self.archive) as z:
            self.assertCountEqual(z.namelist(), [
                'skill/SKILL.md', 'skill/new.md', 'skill/assets/inventory.json',
            ])
            self.assertEqual(z.read('skill/assets/inventory.json'), data)
        names = [entry['path'] for entry in json.loads(self.refresh('--remove', 'new.md'))['files']]
        self.assertEqual(names, ['SKILL.md'])
        self.assertEqual((self.root / 'new.md').read_bytes(), b'new')

    def test_invalid_additions_leave_inventory_intact(self):
        before = self.refresh()
        for name in ('../outside.md', '.local/data.json', 'secret.mp4', 'preview.png',
                     'assets/inventory.json', 'SKILL.md'):
            with self.subTest(name=name):
                if name not in ('assets/inventory.json', 'SKILL.md'):
                    path = self.root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b'synthetic')
                self.assertEqual(self.refresh('--add', name, success=False), before)

    def test_changed_source_leaves_no_partial_zip(self):
        data = self.refresh()
        (self.root / 'SKILL.md').write_bytes(b'change')
        with self.assertRaisesRegex(ValueError, 'Resource changed'):
            write_archive(self.root, self.archive, data)
        self.assertFalse(self.archive.exists())

    def test_existing_zip_is_preserved(self):
        self.archive.write_bytes(b'previous')
        with self.assertRaises(FileExistsError):
            write_archive(self.root, self.archive, self.refresh())
        self.assertEqual(self.archive.read_bytes(), b'previous')
