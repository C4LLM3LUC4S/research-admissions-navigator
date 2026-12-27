"""Package committed local source and the offline page, without credentials or user notes."""
import argparse
import hashlib
import json
import re
import subprocess
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def committed_files(root, tree):
    """Read a pinned tree one binary blob at a time, including paths outside a sparse checkout."""
    entries = subprocess.check_output(["git", "ls-tree", "-rz", tree], cwd=root)
    with subprocess.Popen(["git", "cat-file", "--batch"], cwd=root,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as reader:
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            spec, raw_name = entry.split(b"\t", 1)
            mode, kind, oid = spec.split()
            name = raw_name.decode("utf-8")
            relative = PurePosixPath(name)
            if (kind != b"blob" or mode not in (b"100644", b"100755") or relative.is_absolute()
                    or {".git", ".venv", "artifacts", ".."}.intersection(relative.parts)
                    or "\\" in name or ":" in name):
                raise ValueError("Unexpected source path or type: " + name)
            # Only one request is outstanding. The pipe cannot fill up with unread responses.
            reader.stdin.write(oid + b"\n")
            reader.stdin.flush()
            header = reader.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid, b"blob"] or not header[2].isdigit():
                raise ValueError("Missing or unexpected Git blob: " + name)
            size = int(header[2])
            data = reader.stdout.read(size)
            if len(data) != size or reader.stdout.read(1) != b"\n":
                raise ValueError("Truncated Git blob: " + name)
            yield name, data
        reader.stdin.close()
        if reader.wait():
            raise ValueError("Git could not read the committed source")


def start_here(version):
    packages = "" if version.endswith("-local") else f"""
- 日常使用选轻量包 Yanxiang-{version}-app.zip，含完整应用和本版招生资料。
- 需要查看源码、历史快照和核查记录，选完整包 Yanxiang-{version}-offline.zip。两个包里的应用完全相同，只下载一个即可。
"""
    return f"""# 打开研向 {version}
{packages}
将整个 ZIP 解压到一个新文件夹，再双击 app/index.html。请保留 app 内的全部文件，打开学校官网需要联网。

## 从选校到申请

1. 选学校、学位和入学轮次。输入项目名称或方向，用“加入对比”选取最多三个项目，核对截止时间、申请要求和费用资助。对比只在当前页面保留。
2. 点“收藏项目”，在“我的清单”选择学位、轮次和申请阶段。把项目卡片中的材料加入待办，完成后勾选。按研究方向搜索导师，可以收藏老师并打开个人主页。
3. 在“我的清单”查看未来 30 天的节点。有可导出的节点时，点“导出日历”，将 .ics 文件导入自己的日历。只有日期的节点按全天记录，暂定节点不导出。日历不会自动同步，请到项目官网核对适用人群、截止时间和费用。

## 保存和换设备

清单和个人备注只在本机当前浏览器保存。更换设备、移动文件夹、升级或清理浏览器前，请先到“我的清单”点“下载完整备份”，确认 JSON 文件已保存并妥善保管。

新版支持载入格式 1、2、3、4 的备份。含收藏项目的备份使用格式 4，需用支持申请计划的版本打开。没有收藏项目时仍导出格式 3。点“载入备份”会替换当前清单，建议先备份现有记录。遇到问题请保留原文件。

网页入口 https://c4llm3luc4s.github.io/research-admissions-navigator/
""".encode("utf-8")


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def fingerprint(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def verify_archive(path, expected):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(expected) or set(names) != set(expected):
            raise ValueError("Missing, extra or duplicate archive member")
        for name, digest in expected.items():
            # Reading the complete member also checks its CRC.
            if fingerprint(archive.read(name)) != digest:
                raise ValueError("Packaged member differs: " + name)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_packages(root, out, source, tree, commit_time):
    status = subprocess.check_output(["git", "show", tree + ":STATUS.json"], cwd=root)
    version = json.loads(status)["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-local|a\d+)", version):
        raise ValueError("Use an explicit local prototype or alpha version")
    local = version.endswith("-local")
    out.mkdir(parents=True, exist_ok=False)
    archive = out / (("Yanxiang-local-prototype-" + version.removesuffix("-local") + ".zip")
                     if local else f"Yanxiang-{version}-offline.zip")
    app_archive = out / f"Yanxiang-{version}-app.zip"
    timestamp = time.gmtime(max(315532800, commit_time))[:6]
    files, app_files = {}, {}
    with ExitStack() as stack:
        full = stack.enter_context(zipfile.ZipFile(archive, "x"))
        light = None if local else stack.enter_context(zipfile.ZipFile(app_archive, "x"))

        def write(name, data, shared=False):
            if name in files:
                raise ValueError("Duplicate archive member: " + name)
            files[name] = fingerprint(data)
            for zipped in (full, light) if shared and light else (full,):
                entry = zipfile.ZipInfo(name, timestamp)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                entry.compress_type = zipfile.ZIP_DEFLATED
                zipped.writestr(entry, data)
            if shared:
                app_files[name] = files[name]

        has_notes = False
        snapshot = None
        for name, data in committed_files(root, tree):
            if name == "data/catalog.json":
                snapshot = json.loads(data)["snapshotId"]
            if name == f"releases/v{version}.md":
                has_notes = bool(data.strip())
            write("source/" + name, data)
            if name.startswith("dist/"):
                write("app/" + name.removeprefix("dist/"), data, shared=True)
        if not snapshot or "app/index.html" not in app_files:
            raise ValueError("Missing catalog snapshot or offline app")
        if not local and not has_notes:
            raise ValueError(f"Commit non-empty release notes at releases/v{version}.md before packaging")
        info = {"version": version, "source_commit": source, "source_tree": tree,
                "catalog_snapshot": snapshot, "publicly_deployed": None,
                "deployment_status": "not_checked_by_packager",
                "deployment_note": "网页入口可能更新，打包不证明这一份源码已经部署，需另核实际线上文件。",
                "web_entry": "https://c4llm3luc4s.github.io/research-admissions-navigator/", "contains_personal_profile": False}
        if not local:
            info.update(repository_url="https://github.com/C4LLM3LUC4S/research-admissions-navigator", release_tag="v" + version,
                        artifact_scope="Offline application with evidence-linked coverage, no hosted feedback service")
        write("START_HERE.md", start_here(version), shared=True)
        write("BUILD_INFO.json", json_bytes(info), shared=True)
        write("MANIFEST.json", json_bytes({"source_commit": source, "files": files}))

    digest = verify_archive(archive, files)
    checksums = [digest + "  " + archive.name]
    release = {**info, "archive": archive.name, "bytes": archive.stat().st_size, "sha256": digest}
    if not local:
        app_digest = verify_archive(app_archive, app_files)
        release.update(app_archive=app_archive.name, app_bytes=app_archive.stat().st_size, app_sha256=app_digest)
        metadata = json_bytes(release)
        (out / "RELEASE_INFO.json").write_bytes(metadata)
        checksums.extend([app_digest + "  " + app_archive.name,
                          hashlib.sha256(metadata).hexdigest() + "  RELEASE_INFO.json"])
    (out / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="ascii", newline="\n")
    (out / "summary.json").write_bytes(json_bytes({
        "status": "passed_local_package", **release, "members": len(files), "zip_sha256": digest,
        "scope": "Local committed package CRC, member bytes and hashes. Deployment and public downloads not checked."}))
    return release


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    def git(*parts):
        return subprocess.check_output(["git", *parts], cwd=ROOT).decode().strip()

    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit tracked source changes before packaging")
    source = git("rev-parse", "HEAD")
    tree = git("rev-parse", source + "^{tree}")
    commit_time = int(git("show", "-s", "--format=%ct", source))
    out = args.out.resolve()
    release = build_packages(ROOT, out, source, tree, commit_time)
    with zipfile.ZipFile(out / release["archive"]) as full:
        members = len(full.namelist())
    print(json.dumps({"status": "passed", "archive": str(out / release["archive"]), "members": members,
                      "app_archive": str(out / release["app_archive"]) if "app_archive" in release else None}))


if __name__ == "__main__":
    main()
