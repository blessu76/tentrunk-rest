# tentrunk-rest

트렁크 캠핑 / Tentrunk 웹. GitHub Pages 배포본은 `public/`에 있습니다.

## 로컬 개발

Python 3.9 이상과 로컬 `ipe_web_kit` 클론이 필요합니다.

```sh
python3 scripts/kit_lock.py sync --kit ~/Developer/ipe_web_kit
python3 scripts/build_site.py
bash scripts/check.sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory public
```

12개 언어 카피는 `content/`에, 웹 스타일·그림은 `assets/`에 있습니다.
원본을 고친 뒤 정적 페이지를 다시 생성합니다.

## 저널

웹 빌드에 포함할 글은 `content/journal/`에 둡니다. 로컬에서 검수본을 보려면
`python3 scripts/build_site.py --preview-journal`을 실행한 뒤 `.preview/`를 서빙합니다.
12개 언어판 모두의 Iris 검수가 끝나면 해당 기록과 검수 날짜를 추가하고
`public/`을 다시 생성합니다.

자동 발행 큐는 `~/.ipe/queue/tentrunk/NN-slug/post.json`입니다.
초기 원고는 `ops/queue_seed/`에 있습니다. 다음 원고와 검수 기록을 확인하려면 발행 전용
클론(`~/.ipe/tentrunk-publish/repo`)에서 `python3 ops/publish_next.py --dry-run`을 실행합니다.
서울 시간으로 설정된 맥에서 `ops/rest.ipe.tentrunk-publish.plist`가 매일
12:00~17:44 사이에 고른 슬롯에 도달하면 18:45까지 15분 틱마다 발행을 시도합니다.
저널에는 발행에 성공한 실행의 KST 날짜와 시각(분 단위)을 표시합니다.
발행기는 `main`을 fast-forward로 동기화하고 웹 빌드와 검사 후 커밋합니다.
`TENTRUNK_PUSH=1`에서만 push하며, 로그는 `~/.ipe/logs/tentrunk-publish.log`에 남습니다.
발행을 마친 글은 큐의 `.published/`로 옮깁니다.

## GitHub Pages

도메인은 `tentrunk.ipe.rest`입니다. Pages 소스가 GitHub Actions로 설정되면
`Deploy Tentrunk to GitHub Pages` 워크플로가 `main`의 `public/` 변경을 배포합니다.
앱 설정 링크는 `https://tentrunk.ipe.rest/privacy/`와
`https://tentrunk.ipe.rest/terms/`를 사용합니다.
