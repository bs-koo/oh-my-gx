# 요청 예시

Claude Code 입력창 기준입니다. 같은 이름의 다른 명령이 없으면 `/gx-work`처럼 짧게 불러도 됩니다. Codex는 채팅창에 `oh-my-gx:gx-work로 …`처럼 요청합니다.

```text
/oh-my-gx:gx-work 이 요구사항 문서로 기능 만들고 PR까지 올려줘
/oh-my-gx:gx-work 알림 정책 아이디어를 정리하고 계획까지만 만들어줘
/oh-my-gx:gx-work W01 시작해줘
/oh-my-gx:gx-work 다음에 할 수 있는 작업을 알려줘
/oh-my-gx:gx-work 이 계획대로 테스트 먼저 구현해줘
/oh-my-gx:gx-work 아까 하던 작업 이어서 해줘
/oh-my-gx:gx-tdd 결제 취소 버그를 테스트 먼저 고치고 전체 테스트까지 돌려줘
/oh-my-gx:gx-work 결제 취소 구현 끝났어. 재시도에서 빠진 엣지케이스를 조사해줘
/oh-my-gx:gx-edge-cases --base main src/orders/
```

기본은 검증하고 보고하는 데까지입니다. 커밋·PR은 요청에 적거나("PR까지 올려줘") 설정 `workflowDefaults.stopAt`에 정해 두면 진행하며, SVN 커밋은 직접 합니다. 테스트는 바꾼 부분과 관련된 것만 실행하고, 전체 테스트는 요청했거나 범위를 좁힐 수 없을 때만 돌립니다. 엣지케이스 조사는 변경 코드와 테스트를 읽고 발견 사항을 보고하는 단계에서 끝납니다. [사용 가이드](guide.md)에서 계획 승인·테스트 범위·설정을 확인하세요.
