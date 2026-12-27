import copy
import importlib.util
import json
import subprocess
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("release", Path(__file__).parents[1] / "scripts/publish_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
package_spec = importlib.util.spec_from_file_location("package_local", Path(__file__).parents[1] / "scripts/package_local.py")
package = importlib.util.module_from_spec(package_spec)
package_spec.loader.exec_module(package)
TAG, SOURCE, TREE = "v0.1.0a10", "a" * 40, "b" * 40


def asset(name, data):
    return {"name": name, "size": len(data), "digest": "sha256:" + release.sha(data), "state": "uploaded"}


class Remote:
    def __init__(self, files, published=False, assets=()):
        self.files, self.calls = files, []
        self.row = {"id": 42, "url": "https://api.github.com/repos/" + release.REPOSITORY + "/releases/42",
                    "html_url": "https://github.com/" + release.REPOSITORY + "/releases/tag/" + TAG,
                    "tag_name": TAG, "target_commitish": SOURCE, "draft": not published, "prerelease": True,
                    "assets": [asset(n, files[n]) for n in assets]}

    def find(self, tag):
        return copy.deepcopy(self.row)

    def request(self, method, path, data=None, binary=False):
        self.calls.append((method, path))
        if method == "POST":
            name = path.split("name=")[1]
            self.row["assets"].append(asset(name, data))
        if method == "PATCH":
            self.row["draft"] = data["draft"]
        return copy.deepcopy(self.row)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.files = {"package.zip": b"complete original package", "RELEASE_INFO.json": b"original identity", "SHA256SUMS": b"checksums"}

    def run_publish(self, api):
        return release.publish(api, TAG, SOURCE, "研向", "source notes", self.files)

    def test_partial_draft_resumes_only_missing_assets_then_publishes(self):
        api = Remote(self.files, assets=["package.zip"])
        self.assertEqual(self.run_publish(api)["status"], "published_checked_assets")
        writes = [path for method, path in api.calls if method == "POST"]
        self.assertEqual(len(writes), 2)
        self.assertFalse(any("package.zip" in path for path in writes))
        self.assertEqual(api.calls[-1][0], "PATCH")

    def test_published_release_is_checked_without_mutations(self):
        api = Remote(self.files, published=True, assets=list(self.files))
        self.assertEqual(self.run_publish(api)["status"], "already_published_unchanged")
        self.assertEqual(api.calls, [])

    def test_wrong_repository_source_tag_or_scope_refuses_before_writes(self):
        for key, value in [("url", "https://api.github.com/repos/other/repo/releases/42"), ("target_commitish", "other-source"),
                           ("tag_name", "v0.1.0a9"), ("prerelease", False)]:
            with self.subTest(key=key):
                api = Remote(self.files)
                api.row[key] = value
                with self.assertRaises(ValueError):
                    self.run_publish(api)
                self.assertEqual(api.calls, [])

    def test_different_or_unexpected_remote_asset_is_never_replaced(self):
        for bad in [asset("package.zip", b"old bytes"), asset("private.txt", b"unexpected")]:
            api = Remote(self.files)
            api.row["assets"] = [bad]
            with self.assertRaises(ValueError):
                self.run_publish(api)
            self.assertEqual(api.calls, [])

    def test_upload_failure_preserves_draft_and_no_automatic_mutation_retry(self):
        api = Remote(self.files)
        original = api.request
        def fail(method, path, data=None, binary=False):
            if method == "POST":
                api.calls.append((method, path))
                raise RuntimeError("simulated interrupted upload")
            return original(method, path, data, binary)
        api.request = fail
        with self.assertRaises(RuntimeError):
            self.run_publish(api)
        self.assertEqual(len(api.calls), 1)
        self.assertTrue(api.row["draft"])

    def test_remote_readback_mismatch_keeps_draft(self):
        api = Remote(self.files)
        original = api.request
        def mismatch(method, path, data=None, binary=False):
            row = original(method, path, data, binary)
            if method == "GET":
                row["assets"][0]["digest"] = "sha256:wrong"
            return row
        api.request = mismatch
        with self.assertRaises(ValueError):
            self.run_publish(api)
        self.assertTrue(api.row["draft"])
        self.assertFalse(any(method == "PATCH" for method, path in api.calls))

    def test_missing_tag_endpoint_checks_existing_draft_list(self):
        api = release.GitHub("unused-test-value")
        paths = []
        row = Remote(self.files).row
        def request(method, path):
            paths.append(path)
            return None if "/tags/" in path else [row]
        api.request = request
        self.assertEqual(api.find(TAG)["id"], 42)
        self.assertEqual(len(paths), 2)

    def test_new_release_is_created_once_as_draft_before_assets(self):
        api = Remote(self.files)
        api.find = lambda tag: None
        original = api.request
        def create(method, path, data=None, binary=False):
            if method == "POST" and path.endswith("/releases"):
                api.calls.append((method, path))
                self.assertIs(data["draft"], True)
                self.assertIs(data["prerelease"], True)
                self.assertEqual(data["target_commitish"], SOURCE)
                return copy.deepcopy(api.row)
            return original(method, path, data, binary)
        api.request = create
        self.assertEqual(self.run_publish(api)["status"], "published_checked_assets")
        self.assertEqual(len([p for m, p in api.calls if m == "POST" and p.endswith("/releases")]), 1)

    def test_bounded_release_lookup_never_treats_incomplete_listing_as_absent(self):
        api = release.GitHub("unused-test-value")
        paths = []
        def request(method, path):
            paths.append(path)
            return None if "/tags/" in path else [{"tag_name": "another-tag"}] * 100
        api.request = request
        with self.assertRaises(ValueError):
            api.find(TAG)
        self.assertEqual(len(paths), 4)

    def test_bundle_hash_and_identity_checked_before_any_network(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            name = "Yanxiang-0.1.0a10-offline.zip"
            build = {"source_commit": SOURCE, "source_tree": TREE, "catalog_snapshot": "test-snapshot", "publicly_deployed": None}
            members = {"BUILD_INFO.json": json.dumps(build).encode(), "source/STATUS.json": b'{"version":"0.1.0a10"}'}
            manifest = {"source_commit": SOURCE, "files": {n: {"bytes": len(d), "sha256": release.sha(d)} for n, d in members.items()}}
            with zipfile.ZipFile(folder / name, "w") as z:
                for n, d in members.items():
                    z.writestr(n, d)
                z.writestr("MANIFEST.json", json.dumps(manifest))
            data = (folder / name).read_bytes()
            info = {**build, "release_tag": TAG, "version": TAG[1:], "repository_url": "https://github.com/" + release.REPOSITORY,
                    "archive": name, "bytes": len(data), "sha256": release.sha(data)}
            (folder / "RELEASE_INFO.json").write_text(json.dumps(info), encoding="utf-8")
            files = {name: data, "RELEASE_INFO.json": (folder / "RELEASE_INFO.json").read_bytes()}
            (folder / "SHA256SUMS").write_bytes("".join(release.sha(d) + "  " + n + "\n" for n, d in files.items()).encode())
            self.assertEqual(len(release.bundle_files(folder, TAG, SOURCE, TREE)[1]), 3)
            legacy = (folder / "SHA256SUMS").read_bytes().replace(b"\n", b"\r\n")
            (folder / "SHA256SUMS").write_bytes(legacy)
            self.assertEqual(release.bundle_files(folder, TAG, SOURCE, TREE)[1]["SHA256SUMS"], legacy)
            with self.assertRaises(ValueError):
                release.bundle_files(folder, TAG, "c" * 40, TREE)
            (folder / name).write_bytes(data + b"changed")
            with self.assertRaises(ValueError):
                release.bundle_files(folder, TAG, SOURCE, TREE)


class LightweightPackageTests(unittest.TestCase):
    tag = "v0.1.0a116"

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name) / "fixture"
        cls.root.mkdir()
        cls.inputs = {
            "STATUS.json": b'{"version":"0.1.0a116"}',
            "data/catalog.json": b'{"snapshotId":"test-snapshot"}',
            "releases/v0.1.0a116.md": "测试说明".encode(),
            "dist/index.html": b"<!doctype html>",
            "dist/中文 目录/bytes.bin": b"\x00\n\r\n\xff\n",
            "dist/empty.css": b"",
            "data/snapshots/test.json": b"{}",
        }
        for name, payload in cls.inputs.items():
            path = cls.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        # A tiny tree object exercises the actual binary git pipes; no commit or network.
        subprocess.run(["git", "init", "--quiet"], cwd=cls.root, check=True)
        subprocess.run(["git", "-c", "core.autocrlf=false", "add", "-f", "."], cwd=cls.root, check=True)
        cls.tree = subprocess.check_output(["git", "write-tree"], cwd=cls.root).decode().strip()
        (cls.root / "dist/index.html").write_bytes(b"uncommitted change")
        (cls.root / "dist/private.txt").write_bytes(b"untracked notes")
        out = Path(temp.name) / "original"
        cls.info = package.build_packages(cls.root, out, SOURCE, cls.tree, 1700000000)
        cls.original = {p.name: p.read_bytes() for p in out.iterdir()}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.restore()

    def restore(self):
        for name, data in self.original.items():
            (self.folder / name).write_bytes(data)

    def verify(self):
        return release.bundle_files(self.folder, self.tag, SOURCE, self.tree, {"source/" + n for n in self.inputs})

    def replace_archive(self, prefix, entries):
        """Update outer hashes too, so tests reach the inner member comparisons."""
        name = self.info[prefix + "archive"]
        path = self.folder / name
        with warnings.catch_warnings(), zipfile.ZipFile(path, "w") as z:
            warnings.filterwarnings("ignore", message="Duplicate name:")
            for n, data in entries:
                z.writestr(n, data)
        info = {**self.info, prefix + "bytes": path.stat().st_size, prefix + "sha256": release.sha(path.read_bytes())}
        (self.folder / "RELEASE_INFO.json").write_bytes(package.json_bytes(info))
        self.write_sums([info["archive"], info["app_archive"], "RELEASE_INFO.json"])

    def write_sums(self, names):
        text = "".join(release.sha((self.folder / name).read_bytes()) + "  " + name + "\n" for name in names)
        (self.folder / "SHA256SUMS").write_bytes(text.encode("ascii"))

    def test_both_archives_are_reproducible_and_only_use_committed_bytes(self):
        info, files = self.verify()
        self.assertEqual(set(files), {"Yanxiang-0.1.0a116-app.zip", "Yanxiang-0.1.0a116-offline.zip",
                                      "RELEASE_INFO.json", "SHA256SUMS"})
        self.assertEqual(len(files["SHA256SUMS"].splitlines()), 3)
        expected = {"app/" + n[5:] for n in self.inputs if n.startswith("dist/")}
        with zipfile.ZipFile(self.folder / info["archive"]) as full, zipfile.ZipFile(self.folder / info["app_archive"]) as app:
            self.assertEqual(set(app.namelist()), expected | {"START_HERE.md", "BUILD_INFO.json"})
            for name, data in self.inputs.items():
                self.assertEqual(full.read("source/" + name), data)
            for name in app.namelist():
                self.assertEqual(app.read(name), full.read(name))
            self.assertEqual(json.loads(app.read("BUILD_INFO.json"))["version"], self.tag[1:])
            self.assertIn(info["app_archive"], app.read("START_HERE.md").decode())
        repeat = self.folder / "repeat"
        package.build_packages(self.root, repeat, SOURCE, self.tree, 1700000000)
        self.assertEqual({p.name: p.read_bytes() for p in repeat.iterdir()}, self.original)

    def test_app_cannot_be_removed_or_downgraded_to_the_legacy_bundle(self):
        (self.folder / self.info["app_archive"]).unlink()
        with self.assertRaises(ValueError):
            self.verify()
        stripped = {k: v for k, v in self.info.items() if not k.startswith("app_")}
        (self.folder / "RELEASE_INFO.json").write_bytes(package.json_bytes(stripped))
        self.write_sums([self.info["archive"], "RELEASE_INFO.json"])
        with self.assertRaises(ValueError):
            self.verify()

    def test_app_and_release_information_and_checksums_are_bound(self):
        for key, value in [("app_archive", "../other.zip"), ("app_bytes", 0),
                           ("app_sha256", "bad"), ("artifact_scope", "changed")]:
            with self.subTest(key=key):
                (self.folder / "RELEASE_INFO.json").write_bytes(package.json_bytes({**self.info, key: value}))
                self.write_sums([self.info["archive"], self.info["app_archive"], "RELEASE_INFO.json"])
                with self.assertRaises(ValueError):
                    self.verify()
        self.restore()
        self.write_sums([self.info["archive"], "RELEASE_INFO.json"])
        with self.assertRaises(ValueError):
            self.verify()
        self.restore()
        (self.folder / "extra.zip").write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            self.verify()

    def test_resigned_app_rejects_missing_extra_duplicate_unsafe_or_changed_members(self):
        with zipfile.ZipFile(self.folder / self.info["app_archive"]) as app:
            original = {name: app.read(name) for name in app.namelist()}
        entries = list(original.items())
        variants = [entries[:-1], entries + [entries[0]], entries + [("source/notes", b"extra")],
                    entries + [("app/INDEX.HTML", b"duplicate")], entries + [("app/../index.html", b"unsafe")]]
        variants.extend(list({**original, name: b"changed"}.items()) for name in original)
        for index, entries in enumerate(variants):
            with self.subTest(index=index):
                self.replace_archive("app_", entries)
                with self.assertRaises(ValueError):
                    self.verify()

    def test_full_package_must_match_tree_and_distribution_even_after_resigning(self):
        with zipfile.ZipFile(self.folder / self.info["archive"]) as full:
            original = {n: full.read(n) for n in full.namelist() if n != "MANIFEST.json"}
        for name in ["source/dist/index.html", "source/private.txt", "extra.txt", "app/extra.txt"]:
            with self.subTest(name=name):
                changed = {**original, name: b"changed"}
                manifest = {"source_commit": SOURCE, "files": {n: package.fingerprint(d) for n, d in changed.items()}}
                changed["MANIFEST.json"] = package.json_bytes(manifest)
                self.replace_archive("", changed.items())
                with self.assertRaises(ValueError):
                    self.verify()

    def test_draft_recovers_only_the_missing_lightweight_app(self):
        info, files = self.verify()
        api = Remote(files, assets=[n for n in files if n != info["app_archive"]])
        api.row["tag_name"] = self.tag
        self.assertEqual(release.publish(api, self.tag, SOURCE, "研向", "notes", files)["status"],
                         "published_checked_assets")
        writes = [path.split("name=")[1] for method, path in api.calls if method == "POST"]
        self.assertEqual(writes, [info["app_archive"]])
        api.calls.clear()
        self.assertEqual(release.publish(api, self.tag, SOURCE, "研向", "notes", files)["status"],
                         "already_published_unchanged")
        self.assertEqual(api.calls, [])


if __name__ == "__main__":
    unittest.main()
