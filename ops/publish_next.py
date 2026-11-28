#!/usr/bin/env python3
"""검수된 큐의 첫 글을 빌드·검사한 뒤 main에 발행한다."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

try:
    from .journal_gate import KST, QUEUE, SLOTS
except ImportError:  # launchd가 파일 경로로 실행하는 경우
    from journal_gate import KST, QUEUE, SLOTS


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


def command(*args, timeout=None):
    result = subprocess.run(
        args, cwd=REPO, check=True, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout.strip()


def git(*args):
    return command("git", *args, timeout=GIT_TIMEOUT)


def sync_main():
    git("fetch", "origin", "main")
    git("merge", "--ff-only", "FETCH_HEAD")
    return git("rev-parse", "FETCH_HEAD")


def insert_post(destination, post, message):
    try:
        destination.write_text(json.dumps(post, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(command(sys.executable, "scripts/build_site.py"))
        print(command("/bin/bash", "scripts/check.sh"))
        git("add", "--", str(destination.relative_to(REPO)), "public")
        git("commit", "-m", message, "--trailer", "Room: 2026-11-27-34e3 g16.트렁크캠핑",
            "--trailer", "Room-Task: 트렁크 캠핑 저널 하루 한 편 발행")
    except (subprocess.SubprocessError, OSError):
        git("restore", "--source=HEAD", "--staged", "--worktree", "--", "public")
        git("clean", "-fd", "--", "public")
        if git("ls-files", "--", str(destination.relative_to(REPO))):
            git("restore", "--source=HEAD", "--staged", "--worktree", "--", str(destination.relative_to(REPO)))
        destination.unlink(missing_ok=True)
        raise


def same_manuscript(existing, post):
    return ({key: value for key, value in existing.items() if key not in {"date", "time"}} == post
            and is_iso_date(existing.get("date")) and existing.get("time") in SLOTS)


def deliver(base, folder, queue, today, push_enabled):
    if push_enabled and git("rev-parse", "HEAD") != base:
        try:
            git("push", "origin", "main")
        except (subprocess.SubprocessError, OSError):
            # 방금 만들었거나 본문을 대조한 발행 커밋만 되돌린다. 다음 틱에 원격을 다시 확인한다.
            git("reset", "--keep", base)
            raise
        print("PUSH 완료: origin main")
    receipt = queue / ".last-publish-date"
    pending = receipt.with_suffix(".tmp")
    pending.write_text(today + "\n", encoding="utf-8")
    pending.replace(receipt)
    archive = queue / ".published" / folder.name
    archive.parent.mkdir(exist_ok=True)
    folder.rename(archive)


def run(args, push_enabled):
    folder = next_folder(args.queue)
    if not folder:
        print("STOCK_ALERT: tentrunk 저널 큐가 비었습니다.", file=sys.stderr)
        return 3
    slug = QUEUE_NAME.fullmatch(folder.name)[2]
    destination = REPO / POSTS / f"{slug}.json"

    if not args.dry_run:
        if git("branch", "--show-current") != "main" or git("status", "--porcelain"):
            print("발행 전용 클론에 깨끗한 main이 필요합니다.", file=sys.stderr)
            return 4
        base = sync_main()

    # 릴리스 클론에서 실제 웹 빌드와 같은 로컬 킷을 사용한다.
    sys.path.insert(0, str(REPO))
    from scripts import build_site as site
    post = manuscript(folder, slug, site)
    if args.dry_run:
        when = args.time or "12:00~17:44 슬롯"
        print(f"[dry-run] {args.date} {when} KST · {slug}")
        for lang in ("ko", "en"):
            print(f"  {lang}: {post['editions'][lang]['title']}")
        print(f"  {POSTS / destination.name} 및 저널 12개 언어판")
        return 0

    existing = read_json(destination) if destination.exists() else None
    if existing is not None and not same_manuscript(existing, post):
        raise ValueError(f"기존 저널과 slug가 겹칩니다: {slug}")

    if push_enabled and git("rev-parse", "HEAD") != base:
        # push 전 종료된 실행은 동일 원고를 추가한 단일 커밋일 때만 복구한다.
        relative = destination.relative_to(REPO).as_posix()
        changes = git("diff", "--name-only", base, "HEAD").splitlines()
        if (existing is None or git("rev-list", "--count", f"{base}..HEAD") != "1"
                or not git("log", "-1", "--format=%s").startswith(f"저널: {slug} (")
                or relative not in changes
                or any(path != relative and not path.startswith("public/") for path in changes)):
            raise ValueError("발행 전용 main에 별도 로컬 커밋이 있습니다.")

    archive = args.queue / ".published" / folder.name
    if archive.exists():
        raise ValueError(f"같은 이름의 발행 보관본이 있습니다: {folder.name}")
    if existing is None:
        receipt = args.queue / ".last-publish-date"
        published_today = (receipt.is_file() and receipt.read_text(encoding="utf-8").strip() == args.date)
        if published_today or any(read_json(path).get("date") == args.date
                                  for path in (REPO / POSTS).glob("*.json")):
            print(f"이미 발행했습니다: {args.date} KST")
            return 0
        insert_post(destination, {**post, "date": args.date, "time": args.time},
                    f"저널: {slug} ({args.date} {args.time} KST)")

    deliver(base, folder, args.queue, args.date, push_enabled)
    print(f"발행 완료: {post['editions']['ko']['title']} · {site.BASE}/journal/{slug}/")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=lambda value: Path(value).expanduser().resolve(), default=QUEUE)
    parser.add_argument("--date", default=datetime.now(KST).date().isoformat())
    parser.add_argument("--time")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not is_iso_date(args.date) or (args.time is not None and args.time not in SLOTS):
        parser.error("발행 날짜는 YYYY-MM-DD, 슬롯은 12:00~17:44 HH:MM이어야 합니다.")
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
