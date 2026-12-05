import os
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from repo_monitor.git_inspector import inspect_repository, parse_status_v2


class GitStatusV2Tests(unittest.TestCase):
    def test_parses_branch_sync_and_changed_paths(self):
        raw = (
            '# branch.oid abcdef1234567890\0'
            '# branch.head main\0'
            '# branch.upstream origin/main\0'
            '# branch.ab +2 -1\0'
            '1 .M N... 100644 100644 100644 aaa bbb src/main.py\0'
            '? notes.txt\0'
        )
        data = parse_status_v2(raw)
        self.assertEqual(data['head'], 'abcdef12')
        self.assertEqual(data['branch'], 'main')
        self.assertEqual(data['upstream'], 'origin/main')
        self.assertEqual(data['ahead'], 2)
        self.assertEqual(data['behind'], 1)
        self.assertEqual(data['paths'], ['src/main.py', 'notes.txt'])

    def test_rename_keeps_destination_and_skips_source(self):
        raw = '2 R. N... 100644 100644 100644 aaa bbb R100 new.txt\0old.txt\0'
        self.assertEqual(parse_status_v2(raw)['paths'], ['new.txt'])


class GitActivityInspectionTests(unittest.TestCase):
    def test_each_changed_path_is_stat_ed_once_and_latest_readable_time_is_kept(self):
        for include_readable in (True, False):
            with self.subTest(include_readable=include_readable), tempfile.TemporaryDirectory() as root:
                repo = Path(root)
                subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True, capture_output=True)
                missing = repo / "deleted.txt"
                missing.write_text("deleted", encoding="utf-8")
                subprocess.run(["git", "add", "--", missing.name], cwd=repo, check=True, capture_output=True)
                missing.unlink()
                denied = repo / "denied.txt"
                denied.write_text("denied", encoding="utf-8")
                paths = [missing, denied]
                expected_time = None
                if include_readable:
                    for name, mtime in (("a-newest.txt", 1700000200), ("z-older.txt", 1700000100)):
                        path = repo / name
                        path.write_text(name, encoding="utf-8")
                        os.utime(path, (mtime, mtime))
                        paths.append(path)
                    expected_time = (repo / "a-newest.txt").stat().st_mtime

                calls = Counter()
                original_stat = Path.stat
                targets = set(paths)

                def counted_stat(path, *args, **kwargs):
                    if path in targets:
                        calls[path] += 1
                        if path == denied:
                            raise PermissionError("simulated unreadable file")
                    return original_stat(path, *args, **kwargs)

                with patch.object(Path, "stat", counted_stat):
                    snap = inspect_repository(repo)

                self.assertEqual(snap.error, "")
                self.assertTrue(snap.dirty)
                self.assertEqual(snap.changed_count, len(paths))
                self.assertEqual(snap.latest_activity_ts, expected_time)
                self.assertEqual(calls, Counter({path: 1 for path in paths}))


if __name__ == '__main__':
    unittest.main()
