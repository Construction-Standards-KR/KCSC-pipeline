# KCSC API 수집 파이프라인

API에서 KDS·KCS 현행 본문을 받은 뒤 [KCSC-compiler](https://github.com/Construction-Standards-KR/KCSC-compiler)에서 변환하고, [KCSC](https://github.com/Construction-Standards-KR/KCSC)에 검증된 결과만 발행합니다. 브라우저와 뷰어 수집은 사용하지 않습니다.

GitHub Actions에서 **KCSC API archive**를 수동 실행해 수집량을 지정할 수 있습니다. 정기 실행은 매일 04:23, 16:23 KST이며, 기본 배치는 60개입니다. 같은 원천 ID로 이미 보관한 판본은 건너뜁니다. 현행판을 제공하지 않는 항목과 변환 검토가 필요한 항목은 공개 저장소의 `data/_inventory/api_tracking.json`에 기록합니다.

초기 수집은 수동 실행에서 `full_catalog`를 켭니다. 배치별로 검증된 결과를 먼저 발행합니다. 중단 뒤 다시 시작하면 이미 발행한 판본은 건너뜁니다. API가 접근을 거부하거나 요청 제한을 반환하면 추가 호출 없이 종료합니다. 기존 보류 항목도 재검사하려면 `retry_review`를 함께 켭니다.

변환기를 보완한 뒤 `review_only`와 `full_catalog`를 켜면 현재 판본이 `compiler_review`인 책자만 다시 처리합니다. API 본문이 없던 책자나 이미 발행한 판본은 이 실행에서 다시 처리하지 않습니다.

수집 인증은 Actions Secret `KCSC_API_KEY`에 둡니다. 컴파일러 읽기와 자료 저장소 쓰기는 GitHub App에서 별도 단기 토큰을 발급받습니다. Actions 변수 `KCSC_GITHUB_APP_CLIENT_ID`와 Secret `KCSC_GITHUB_APP_PRIVATE_KEY`가 필요합니다. API가 노출하지 않는 과거 본문은 수집할 수 없습니다.

`KCSC_PUBLICATION_ENABLED`가 `true`일 때만 수집·발행이 실행됩니다. 이전이나 인증 변경 시 이 변수를 비활성화한 채 `verify_only`를 실행하면 API 호출이나 커밋 없이 GitHub 접근만 검증합니다.

바른 키는 `BAREUN_API_KEY`에 저장하며, 수집 키를 컴파일러에 넘기지 않습니다. 수동 실행에서 `refresh_keywords`를 켜면 API가 원본을 계속 제공하는 현행 보관판의 색인어만 교체합니다. 기존 색인 전부 재검사에는 `full_catalog`를 함께 켭니다.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -q
python api_fetch.py --archive ../KCSC/data --spool work/batch-01 --limit 60
```
