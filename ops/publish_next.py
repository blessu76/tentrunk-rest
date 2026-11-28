#!/usr/bin/env python3
"""검수된 큐의 첫 글을 빌드·검사한 뒤 main에 발행한다."""

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

try:
    from .journal_gate import FIRST_SLOT, KST, LAST_TICK, QUEUE
except ImportError:  # launchd가 파일 경로로 실행하는 경우
    from journal_gate import FIRST_SLOT, KST, LAST_TICK, QUEUE


REPO = Path(__file__).resolve().parents[1]
POSTS = Path("content/journal")
QUEUE_NAME = re.compile(r"([0-9]+)-([a-z0-9]+(?:-[a-z0-9]+)*)")
GIT_TIMEOUT = 60


def next_folder(queue):
    if not queue.is_dir():
        return None
    folders = []
    for folder in queue.iterdir():
        match = QUEUE_NAME.fullmatch(folder.name)
        if match and folder.is_dir():
            folders.append((int(match[1]), folder))
    return min(folders)[1] if folders else None


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def is_iso_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def is_publication_time(value):
    return (isinstance(value, str)
            and re.fullmatch(r"[0-9]{2}:[0-5][0-9]", value) is not None
            and FIRST_SLOT <= value <= LAST_TICK)


def manuscript(folder, slug, site):
    post = read_json(folder / "post.json")
    if not isinstance(post, dict) or set(post) - {"image", "image_height", "editions", "sources"}:
        raise ValueError(f"{folder.name}: 원고 형식 또는 발행 날짜 필드를 확인하세요.")
    name = post.get("image")
    if (not nonempty(name) or not re.fullmatch(r"[a-z0-9-]+\.(webp|png|gif|jpe?g)", name)
            or not (site.ROOT / "assets" / name).is_file()):
        raise ValueError(f"{folder.name}: 게임 화면 이미지가 필요합니다.")
    height = post.get("image_height", 975)
    if type(height) is not int or height < 1:
        raise ValueError(f"{folder.name}: 이미지 높이가 올바르지 않습니다.")

    editions = post.get("editions")
    if not isinstance(editions, dict):
        raise ValueError(f"{folder.name}: 언어판이 필요합니다.")
    for lang, edition in editions.items():
        if not isinstance(edition, dict):
            raise ValueError(f"{folder.name}/{lang}: 언어판 형식이 올바르지 않습니다.")
        body = edition.get("body")
        if (not all(nonempty(edition.get(key)) for key in ("title", "summary", "alt"))
                or not isinstance(body, list) or not body or not all(map(nonempty, body))
                or not is_iso_date(edition.get("copy_review_date"))):
            raise ValueError(f"{folder.name}/{lang}: 제목·요약·대체 문구·본문·검수 날짜를 확인하세요.")
    problems = site.journal.check_post(site.post_editions(slug, post))
    if problems:
        raise ValueError(f"{folder.name}: " + ", ".join(problems))

    sources = post.get("sources", [])
    if not isinstance(sources, list):
        raise ValueError(f"{folder.name}: 출처는 목록이어야 합니다.")
    for source in sources:
        if (not isinstance(source, dict) or not nonempty(source.get("label"))
                or not nonempty(source.get("url"))):
            raise ValueError(f"{folder.name}: 출처 이름과 주소가 필요합니다.")
        url = urlsplit(source["url"])
        if url.scheme != "https" or not url.hostname:
            raise ValueError(f"{folder.name}: 출처에는 HTTPS 주소를 사용하세요.")
    return post


def command(*args, cwd=None, env=None, timeout=None):
    result = subprocess.run(
        args, cwd=cwd or REPO, check=True, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})},
    )
    return result.stdout.strip()


def git(*args, **kwargs):
    return command("git", *args, timeout=GIT_TIMEOUT, **kwargs)


def clean_main():
    return (git("branch", "--show-current") == "main"
            and not git("--no-optional-locks", "status", "--porcelain"))


def publication_base(local, push_enabled):
    git("fetch", "--no-tags", "--refmap=", "origin", "refs/heads/main")
    remote = git("rev-parse", "FETCH_HEAD")
    common = git("merge-base", local, remote)
    if common == local:
        return remote
    if not push_enabled and common == remote:
        return local
    raise ValueError("발행 전용 main에 별도 로컬 커밋이 있습니다.")


def checkout_snapshot(root, base):
    # Git 객체와 설정만 운영 클론을 공유한다. 작업 파일과 인덱스는 실행마다 따로 둔다.
    snapshot_git = partial(git, "--git-dir", git("rev-parse", "--absolute-git-dir"),
                           "--work-tree", str(root), cwd=root,
                           env={"GIT_INDEX_FILE": str(root.parent / "index")})
    snapshot_git("read-tree", base)
    snapshot_git("checkout-index", "--all")
    shutil.copytree(REPO / "vendor/ipe_web_kit", root / "vendor/ipe_web_kit")
    return snapshot_git


def load_site(root):
    sys.path.insert(0, str(root))
    from scripts import build_site
    return build_site


def insert_post(root, snapshot_git, base, destination, post, slug):
    destination.write_text(json.dumps(post, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(command(sys.executable, "scripts/build_site.py", cwd=root))
    print(command("/bin/bash", "scripts/check.sh", cwd=root))
    snapshot_git("add", "--", destination.relative_to(root).as_posix(), "public")
    message = (f"저널: {slug} ({post['date']} {post['time']} KST)\n\n"
               "Room: 2026-11-27-34e3 g16.트렁크캠핑\n"
               "Room-Task: 트렁크 캠핑 저널 하루 한 편 발행")
    return snapshot_git("commit-tree", snapshot_git("write-tree"), "-p", base, "-m", message)


def same_manuscript(existing, post):
    return (isinstance(existing, dict)
            and {key: value for key, value in existing.items() if key not in {"date", "time"}} == post
            and is_iso_date(existing.get("date")) and is_publication_time(existing.get("time")))


def deliver(local, commit, push_enabled):
    if not clean_main() or git("rev-parse", "HEAD") != local:
        raise ValueError("발행 도중 운영 클론이 변경되었습니다.")
    if push_enabled:
        # 새 커밋의 부모는 fetch한 main이다. 원격 main이 앞서면 다음 틱에서 다시 시도한다.
        git("push", "--no-follow-tags", "origin", f"{commit}:refs/heads/main")
        print("PUSH 완료: origin main")
    else:
        git("merge", "--ff-only", commit)


def last_publication(receipt):
    try:
        day = receipt.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    return day if is_iso_date(day) else ""


def archive_post(folder, archive, receipt, post_date):
    if post_date > last_publication(receipt):
        pending = receipt.with_suffix(".tmp")
        pending.write_text(post_date + "\n", encoding="utf-8")
        pending.replace(receipt)
    archive.parent.mkdir(exist_ok=True)
    folder.rename(archive)


def stock_alert():
    print("STOCK_ALERT: tentrunk 저널 큐가 비었습니다.", file=sys.stderr)
    return 3


def dry_run(args, folder):
    slug = QUEUE_NAME.fullmatch(folder.name)[2]
    post = manuscript(folder, slug, load_site(REPO))
    when = args.time or f"{FIRST_SLOT}~{LAST_TICK} 실행 시간대"
    print(f"[dry-run] {args.date} {when} KST · {slug}")
    for lang in ("ko", "en"):
        print(f"  {lang}: {post['editions'][lang]['title']}")
    print(f"  {POSTS / (slug + '.json')} 및 저널 12개 언어판")
    return 0


def publish_snapshot(args, folder, receipt, root, snapshot_git, local, base, push_enabled):
    site = load_site(root)
    while folder is not None:
        slug = QUEUE_NAME.fullmatch(folder.name)[2]
        destination = root / POSTS / f"{slug}.json"
        archive = args.queue / ".published" / folder.name
        if archive.exists():
            raise ValueError(f"같은 이름의 발행 보관본이 있습니다: {folder.name}")
        post = manuscript(folder, slug, site)

        if destination.exists():
            existing = read_json(destination)
            if not same_manuscript(existing, post):
                raise ValueError(f"기존 저널과 slug가 겹칩니다: {slug}")
            print(command(sys.executable, "scripts/build_site.py", "--check", cwd=root))
            archive_post(folder, archive, receipt, existing["date"])
            print(f"발행 확인 및 보관: {slug} · {existing['date']} KST")
            if existing["date"] >= args.date:
                return 0
            # 이전 날짜의 원격 발행을 정리한 뒤 오늘 발행 여부를 확인한다.
            folder = next_folder(args.queue)
            continue

        if (last_publication(receipt) >= args.date
                or any(read_json(path).get("date") == args.date for path in (root / POSTS).glob("*.json"))):
            print(f"이미 발행했습니다: {args.date} KST")
            return 0
        commit = insert_post(root, snapshot_git, base, destination,
                             {**post, "date": args.date, "time": args.time}, slug)
        deliver(local, commit, push_enabled)
        archive_post(folder, archive, receipt, args.date)
        print(f"발행 완료: {post['editions']['ko']['title']} · {site.BASE}/journal/{slug}/")
        return 0
    return stock_alert()


def run(args, push_enabled):
    folder = next_folder(args.queue)
    receipt = args.queue / ".last-publish-date"
    if folder is None:
        return 0 if not args.dry_run and last_publication(receipt) == args.date else stock_alert()
    if args.dry_run:
        return dry_run(args, folder)
    if not clean_main():
        print("발행 전용 클론에 깨끗한 main이 필요합니다.", file=sys.stderr)
        return 4
    local = git("rev-parse", "HEAD")
    base = publication_base(local, push_enabled)
    with TemporaryDirectory(prefix="tentrunk-publish-") as directory:
        root = Path(directory) / "site"
        root.mkdir()
        snapshot_git = checkout_snapshot(root, base)
        return publish_snapshot(args, folder, receipt, root, snapshot_git, local, base, push_enabled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=lambda value: Path(value).expanduser().resolve(), default=QUEUE)
    parser.add_argument("--date", default=datetime.now(KST).date().isoformat())
    parser.add_argument("--time")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not is_iso_date(args.date) or (args.time is not None and not is_publication_time(args.time)):
        parser.error(f"발행 날짜는 YYYY-MM-DD, 시각은 {FIRST_SLOT}~{LAST_TICK} KST의 HH:MM이어야 합니다.")
    if not args.dry_run and args.time is None:
        parser.error("실제 발행에는 --time이 필요합니다.")

    try:
        if args.dry_run or not args.queue.is_dir():
            return run(args, push_enabled=False)
        with (args.queue / ".publish.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return run(args, push_enabled=os.environ.get("TENTRUNK_PUSH") == "1")
    except BlockingIOError:
        print("발행기가 이미 실행 중입니다.", file=sys.stderr)
    except subprocess.CalledProcessError as exc:
        print(f"명령 실패: {exc.cmd[0]}\n{exc.stdout or ''}{exc.stderr or ''}", file=sys.stderr)
    except (subprocess.TimeoutExpired, OSError, ValueError, ModuleNotFoundError) as exc:
        print(f"발행 중단: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
