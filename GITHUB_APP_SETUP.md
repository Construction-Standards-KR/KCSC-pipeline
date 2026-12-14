# KCSC 발행용 GitHub App

[조직의 New GitHub App 화면](https://github.com/organizations/Construction-Standards-KR/settings/apps/new)에서 다음 설정으로 앱을 등록합니다.

| 항목 | 값 |
| --- | --- |
| GitHub App name | `Construction Standards Publisher` |
| Homepage URL | `https://github.com/Construction-Standards-KR` |
| Webhook | Active 해제 |
| Repository permissions | Contents: Read and write, 나머지는 기본값 |
| Where can this GitHub App be installed? | Only on this account |

등록 후 **Client ID**를 확인하고 **Generate a private key**로 PEM을 내려받습니다. PEM은 채팅이나 Git에 올리지 않습니다. `KCSC-pipeline`에 Client ID는 Actions 변수 `KCSC_GITHUB_APP_CLIENT_ID`, PEM은 Actions Secret `KCSC_GITHUB_APP_PRIVATE_KEY`로 등록합니다.

조직에서 앱을 설치할 때 **Only select repositories**를 선택해 `KCSC`와 `KCSC-compiler`만 선택합니다. 워크플로는 컴파일러를 읽을 때 해당 저장소 전용 읽기 토큰을, 데이터를 푸시할 때 자료 저장소 전용 쓰기 토큰을 발급하고 사용 후 폐기합니다. 앱 자체의 Contents 쓰기 권한은 두 저장소에 부여되지만, 컴파일러를 내려받는 토큰은 읽기로 제한합니다. 단계별 토큰을 검증하며, 개인 접근 토큰이나 조직의 SSH 배포 키 허용이 필요하지 않습니다.

`KCSC_PUBLICATION_ENABLED`를 비활성화한 뒤 [검증 전용 워크플로](https://github.com/Construction-Standards-KR/KCSC-pipeline/actions/workflows/verify-github-app.yml)를 실행하세요. 컴파일러 체크아웃과 자료 저장소의 푸시 권한을 dry-run으로 확인하며 KCSC·바른 API를 호출하거나 커밋을 올리지 않습니다. 검증을 통과하면 `KCSC_PUBLICATION_ENABLED`를 `true`로 설정합니다. KCSC 수집 키와 바른 키는 기존 Actions Secret에 유지합니다.
