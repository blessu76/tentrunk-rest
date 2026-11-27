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

원고는 `content/journal/`에 둡니다. 로컬에서 검수본을 보려면
`python3 scripts/build_site.py --preview-journal`을 실행한 뒤 `.preview/`를 서빙합니다.
12개 언어판 모두의 Iris 검수가 끝나면 해당 기록과 검수 날짜를 추가하고
`public/`을 다시 생성합니다.

## GitHub Pages

도메인은 `tentrunk.ipe.rest`입니다. Pages 소스가 GitHub Actions로 설정되면
`Deploy Tentrunk to GitHub Pages` 워크플로가 `public/`을 배포합니다.
앱 설정 링크는 `https://tentrunk.ipe.rest/privacy/`와
`https://tentrunk.ipe.rest/terms/`를 사용합니다.
