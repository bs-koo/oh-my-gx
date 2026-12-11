> 호출 전제: gx-context/SKILL.md가 인자 파싱·모드 선택·하네스 적응을 완료했다. 이 파일의 상대경로는 gx-context/SKILL.md 위치를 기준으로 해석한다.

## 모드 D: 갱신

기존 도메인의 context를 갱신한다.

### D-1. 기존 문서 읽기

`context/{도메인}/`의 README.md, glossary.md, architecture.md, status.md를 Read한다.

### D-2. 변경 소스 파악

- 문서 기반 모드(C-4)가 위임한 경우: 입력 내용과 기존 context를 비교하여 변경 항목을 식별하고 D-3으로 간다. 요구사항 원장과 작업 계획은 위임한 쪽(C-4-1, C-5)이 처리한다.
- 직접 갱신 모드로 들어온 경우: 요청에 갱신 항목이 드러나 있으면("결제 용어 정리해줘" → 용어, "담당자 바꿔줘" → 담당자, 요구사항 문장 → 요구사항) 묻지 않고 그 항목으로 진행한다. 무엇을 갱신할지 정해지지 않았을 때만 아래 질문을 한다.
  ```
  AskUserQuestion(
    questions: [{
      header: "갱신 항목",
      question: "어떤 내용을 갱신하시겠습니까?",
      multiSelect: true,
      options: [
        { label: "요구사항 추가·변경", description: "선택하면 후속 질문에서 요구사항 내용이나 파일 경로를 받아 원장과 작업 계획에 반영합니다" },
        { label: "용어·아키텍처", description: "glossary.md나 architecture.md를 갱신합니다" },
        { label: "담당자 변경", description: "README.md의 담당자 정보를 갱신합니다" }
      ]
    }]
  )
  ```
  - "요구사항 추가·변경"을 고르면 요구사항 본문이나 파일 경로를 후속 질문으로 받고 실제 답변을 기다린다. 받은 내용을 `REQUIREMENT_INPUT`으로 두고, 이 도메인을 지정 도메인으로, `INPUT_SCOPE`를 `추가분`으로 정해 `Read("modes/from-document.md")`의 C-1부터 실행한다. 함께 고른 다른 항목은 그 절차의 C-4에서 이 파일의 D-3~D-4로 처리한다.
  - 나머지 항목만 골랐으면 D-3으로 간다.

### D-3. 변경 제안

변경 항목을 구체적으로 제안한다:
- "glossary.md에 '{용어}' 추가를 제안합니다."
- "README.md의 '배경' 섹션에 다음 내용 추가를 제안합니다: ..."
- "architecture.md에 '{컴포넌트}' 추가를 제안합니다."

### D-4. 사용자 확인 후 반영

사용자가 승인한 변경만 Edit으로 반영한다. 동일 변경분이 앞선 대화에서 명시적으로 승인됐다면 그 source를 기록하고 다시 묻지 않는다. 문서 수정 시 수정일을 갱신한다.

---

## 주제 문서 헤더 템플릿

아래는 개발 중 확정한 정책·구조를 `context/` 주제 문서로 남길 때 쓰는 헤더 형식이다. `/gx-context` 실행 시에는 생성하지 않는다.

```markdown
# {제목}

- 작성일: YYYY-MM-DD
- 수정일: YYYY-MM-DD
- 관련 레포: {org/repo}
```
