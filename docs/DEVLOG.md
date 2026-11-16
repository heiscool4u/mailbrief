# 개발 기록 (DEVLOG)

이 파일은 개발 중 실제로 쓴 핵심 프롬프트와 실제로 겪은 문제·해결을 그때그때 기록한다. README의 해당 절은 여기서만 뽑는다. 사후에 지어내지 않는다.

항목 형식:

```
## 날짜 / 태스크
- 프롬프트 요지:
- 문제와 해결:
```

## 2026-11-16 / T1 저장소 골격
- 프롬프트 요지: LLM 코딩 에이전트에게 계획 수립을 맡기고 태스크별로 쪼개 위임했다. T1은 저장소 골격, 공통 자료형(Mail, Priority, Result), CLI 자리표시자 작성.
- 문제와 해결: 시스템 파이썬 3.14.6의 새 venv에 requirements의 패키지 6종을 설치했을 때 휠·빌드 문제는 없었다. 설치된 버전을 `pip freeze`로 확인해 requirements.txt에 `==`로 고정했다. 공개 저장소이므로 커밋자 정보는 이 저장소의 로컬 git 설정에만 noreply 주소로 지정했다.

## 2026-11-16 / T3 메일 소스(mock, Gmail readonly)
- 프롬프트 요지: 소스 인터페이스(`fetch_unread(limit)` 하나), JSON mock 소스(패키지 위치 기준 기본 경로, 항목 id·필드를 밝히는 ValueError), Gmail 소스(스코프 gmail.readonly 하나, 로컬 서버 OAuth, 토큰 0600 저장, 비밀값 출력 금지, 파싱은 네트워크 없는 순수 함수 `parse_message`, 서비스 객체 주입)를 요청했다. 실제 OAuth·Gmail 호출은 하지 않고 가상 픽스처와 가짜 서비스로만 테스트하라는 조건을 붙였다.
- 문제와 해결: 가상 Gmail 픽스처의 `internalDate`(밀리초)를 처음에 손으로 적은 값이 2025년이어서, Date 헤더가 없을 때 internalDate로 대체하는 테스트가 실패했다. 2026-11-16 UTC 기준 값을 계산해 넣어 고쳤다. ruff가 타입 검사 실패에 ValueError 대신 TypeError를 권하는 TRY004를 냈는데, mock 로더 오류를 ValueError 하나로 통일하는 것이 요구사항이라 해당 줄에만 `noqa: TRY004`를 달았다. RFC 2047 보낸이 이름은 From 헤더 전체를 먼저 디코딩하면 이름 속 쉼표 등이 주소 분리를 깨뜨릴 수 있어, `parseaddr`로 먼저 나눈 뒤 이름만 디코딩했다. Gmail `messages.list`는 `maxResults`를 남은 개수로 줄여 가며 limit에 닿거나 nextPageToken이 없을 때 멈춘다.
