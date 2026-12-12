# KCSC API 수집 파이프라인

API에서 KDS·KCS 현행 본문을 받은 뒤 [KCSC-compiler](https://github.com/Hajiie/KCSC-compiler)에서 변환하고, [KCSC](https://github.com/Hajiie/KCSC)에 검증된 결과만 발행합니다. 브라우저와 뷰어 수집은 사용하지 않습니다.

GitHub Actions에서 **KCSC API archive**를 수동 실행해 수집량을 지정할 수 있습니다. 정기 실행은 매일 04:23, 16:23 KST이며, 기본 배치는 60개입니다. 같은 원천 ID로 이미 보관한 판본은 건너뜁니다. 현행판을 제공하지 않는 항목과 변환 검토가 필요한 항목은 공개 저장소의 `data/_inventory/api_tracking.json`에 기록합니다.

수집 인증은 Actions Secret `KCSC_API_KEY`에, 컴파일러 읽기와 자료 저장소 쓰기는 각각 별도 배포 키에 둡니다. API가 노출하지 않는 과거 본문은 수집할 수 없습니다.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -q
python api_fetch.py --archive ../KCSC/data --spool work/batch-01 --limit 60
```
