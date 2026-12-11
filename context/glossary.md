# 공통 용어 사전

> 도메인을 가리지 않고 프로젝트 전체에서 쓰이는 용어입니다.
> 도메인별 용어는 `context/{도메인}/glossary.md`를 참조하세요.
> 이 파일은 플러그인의 예시입니다. 4계층 아키텍처·네이밍 규칙 같은 항목은 Java Spring 프로젝트를 가정한 샘플이며, 소비 프로젝트는 `/oh-my-gx:gx-context`로 자체 용어 사전을 만듭니다.

| 용어 | 설명 |
|------|------|
| oh-my-gx | 프로젝트 지식 관리부터 개발·검증·PR까지 지원하는 AI 개발 플러그인. 특정 언어에 묶이지 않으며, 언어별 빌드·테스트 명령은 프로젝트 설정(`projectTypes`)에 등록한다 |
| GH | GitHub (github.com) |
| PRD | Product Requirements Document. 제품 요구사항 문서. v4.0.0부터 gx-tdd가 기본으로 만드는 산출물은 아니다 |
| context/ | 도메인별 아키텍처·용어·구현 상태를 정리하는 디렉토리 |
| 4계층 아키텍처 | interfaces → application → domain → infrastructure 패키지 구조 |
| Facade 패턴 | Controller에서 호출하는 유스케이스 오케스트레이터. Service를 조합 |
| BaseEntity | 모든 JPA 엔티티의 부모. id, createdAt, updatedAt, deletedAt 자동 관리 |
| ApiResponse | 통합 API 응답 래퍼. meta(result, errorCode, message) + data |
| Spotless | Gradle 코드 포맷터 플러그인. 네이버 코딩 컨벤션 적용 |
| 완료 기준 | gx-tdd가 지키는 끝의 정의. 바뀐 동작마다 고치기 전에 실패한 테스트가 있고, 테스트 기대값을 약하게 바꾸지 않았으며, gx-verify(관련 테스트·빌드)를 통과한 상태. v4.0.0에서 전체/핵심 모드와 단계 절차를 대체했다 |
| 앱 실행 확인 | 로컬에서 앱을 띄워 바꾼 기능을 직접 확인하는 gx-verify의 선택 단계. 띄우는 데 오래 걸릴 수 있어 기본으로는 하지 않고 사용자가 요청했을 때만 한다 |
| 표준/에코 프로파일 (standard/eco) | v4.0.0에서 없앤 서브에이전트 모델 수준 선택. 지금은 메인 작업은 세션 모델, 서브에이전트는 역할에 정해진 모델(v4.1.0부터 모두 opus)을 쓴다. config에 남은 `modelProfile` 값은 쓰지 않는다 |
| 무인 루프 (`--ralph`) | v3.0.0에서 제거한 무인 반복 실행(gx-ralph). 지금은 `--ralph`나 "랄프로 …" 요청을 받으면 지원 중단을 알리고 실행하지 않으며, 일반 개발이나 커밋으로 바꿔 진행하지도 않는다. 남은 `ralph.lock`·진행 중 기록은 지우거나 바꾸지 않고, 그런 브랜치에서는 커밋·PR이 중단된다 |

## 네이밍 규칙

### 도메인 엔티티

도메인 엔티티 클래스는 **도메인 이름 그대로** 짓는다. `Model`, `Entity` 등의 접미사를 붙이지 않는다.

| O (올바른 예) | X (잘못된 예) |
|--------------|-------------|
| `User` | `UserModel`, `UserEntity` |
| `Order` | `OrderModel`, `OrderEntity` |
| `Payment` | `PaymentModel`, `PaymentEntity` |

### 레이어별 클래스 네이밍

| 레이어 | 패턴 | 예시 |
|--------|------|------|
| domain | `{이름}` | `User`, `Order` |
| domain (repository) | `{이름}Repository` | `UserRepository` |
| application (service) | `{이름}Service` | `UserService` |
| application (facade) | `{이름}Facade` | `UserFacade` |
| interfaces (controller) | `{이름}Controller` | `UserController` |
| interfaces (DTO) | `{이름}Request`, `{이름}Response` | `UserCreateRequest`, `UserResponse` |
