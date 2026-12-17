# KCSC API 수집·발행 파이프라인

[국가건설기준센터 API](https://kcsc.re.kr/support/api)의 `CodeList`와 `CodeViewer`로 KDS·KCS 현행판을 수집합니다. 책자 코드와 원천 ID가 맞는 API 응답만 [KCSC-compiler](https://github.com/Construction-Standards-KR/KCSC-compiler)에 넘기고, 검증된 결과를 [KCSC 아카이브](https://github.com/Construction-Standards-KR/KCSC)에 발행합니다. 브라우저 크롤링은 사용하지 않습니다.

## GitHub Actions

[**KCSC API archive**](https://github.com/Construction-Standards-KR/KCSC-pipeline/actions/workflows/kcsc-sync.yml)는 매일 04:23, 16:23 KST에 실행됩니다. 기본 배치는 60개이고, 같은 원천 ID로 이미 보관된 판본은 건너뜁니다. 기존 판본은 유지하며, 배치별로 커밋합니다.

| 수동 실행 옵션 | 용도 |
| --- | --- |
| `batch_size` | 배치당 처리할 현행판 수(1~100) |
| `full_catalog` | 미처리 현행판을 여러 배치로 이어서 수집 |
| `retry_review` | 이전에 API 본문 부재나 변환 검토로 남은 현행판도 다시 시도 |
| `review_only` | 변환 검토(`compiler_review`) 상태인 같은 현행판만 다시 시도 |
| `refresh_keywords` | 원보관판과 같은 API 본문을 확인할 수 있는 자료의 색인어만 갱신 |
| `formulas_only` | KCSC API를 호출하지 않고 보관 판본의 수식 Markdown만 갱신 |
| `formula_limit` | Gemini로 보낼 새 수식 이미지 수의 상한. 기본 120개, 0이면 저장된 변환 결과만 본문에 반영 |
| `verify_only` | API 호출이나 발행 없이 GitHub App의 체크아웃·푸시 권한 검증 |

API가 접근을 거부하거나 요청 제한을 반환하면 추가 호출을 멈춥니다. 이미 발행한 배치는 유지됩니다. 미보관 사유는 [공개 수집 상태](https://github.com/Construction-Standards-KR/KCSC/blob/main/data/_inventory/api_tracking.json)에 기록합니다.

## 인증과 운영

- 수집에는 Actions Secret `KCSC_API_KEY`, 컴파일러의 바른 색인어 분석에는 `BAREUN_API_KEY`를 사용합니다. KCSC 수집 키는 컴파일러에 넘기지 않습니다.
- 수식 OCR은 Actions Secret `GEMINI_API_KEY`가 있을 때 실행합니다. 이미지 해시별 결과를 자료 저장소 `data/formulas/`에 발행하고 이후 실행에서 재사용합니다. 본문 문장, 표, 용어·기호 정의와 그림 캡션의 기호, 번호 없는 독립 수식에서 LaTeX나 일반 텍스트를 얻으면 본문에 발행합니다. 그림 및 판독이 불확실한 결과는 원본 이미지로 표시합니다. 새 이미지 최대 36개마다 경과를 발행합니다. 오류가 발생하면 완료한 결과를 먼저 발행합니다.
- GitHub App은 읽기 토큰으로 컴파일러를 가져오고, 별도의 쓰기 토큰으로 자료 저장소에 발행합니다. [GitHub App 설정](GITHUB_APP_SETUP.md)에 필요한 Secret과 변수를 정리했습니다.
- `KCSC_PUBLICATION_ENABLED=true`일 때만 수집·발행합니다. 인증 변경 후에는 [검증 전용 워크플로](https://github.com/Construction-Standards-KR/KCSC-pipeline/actions/workflows/verify-github-app.yml)로 먼저 확인하세요. 비밀 값과 원본 API 응답은 공개 저장소에 커밋하지 않습니다.

## 로컬에서 한 책자 수집

이 저장소 루트에서 실행합니다. `KCSC_API_KEY`를 설정한 뒤 매번 새 spool 경로를 사용하세요. 아래 명령은 API 응답을 수집하지만 커밋하거나 푸시하지 않습니다.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -q
python api_fetch.py --archive ../kcsc-local/data --spool ../kcsc-local/spool/batch-01 --limit 1 --code KDS413030
```

다음 단계는 [컴파일러 실행 방법](https://github.com/Construction-Standards-KR/KCSC-compiler#로컬-변환)을 참고하세요.
