# dajim (다짐)

CLAUDE.md나 AGENTS.md에 적어 둔 규칙을 에이전트가 얼마나 지켰는지, 이미 지나간 세션에서 셉니다.

규칙은 적어 두지만 지켜지는지는 잘 모릅니다. 실제 지침 파일과 그 아래에서 에이전트가 만든 커밋을 살핀 연구에서는 지시가 대체로 지켜졌지만, 꾸준히 지켜지는 것과 전혀 지켜지지 않는 것으로 뚜렷이 갈렸습니다([arXiv 2611.13709](https://arxiv.org/abs/2611.13709)). dajim은 내 규칙이 어느 쪽인지 보여 줍니다.

[English](https://github.com/hyeonjoong/dajim/blob/main/README.md) | [기획서](https://github.com/hyeonjoong/dajim/blob/main/docs/planning.ko.md)

## 시작

```bash
pip install git+https://github.com/hyeonjoong/dajim
```

```bash
dajim read CLAUDE.md
```

줄마다 맞는 검사를 제안해 `dajim.toml`에 적습니다. 한국어와 영어 규칙을 읽습니다. 문장 형태로 고른 것이라 틀릴 수 있으니 읽고 고친 뒤 잽니다. 규칙에 없는 것을 가정한 검사에는 `guess`가 붙고, 보고서는 규칙 문장 아래에 검사 내용(check)과 가정(guess)을 함께 보여 줍니다.

```bash
dajim measure
```

```bash
dajim report
```

```text
     91%  Use `pnpm`, not `npm`.
          kept 10 of 11 commands, 95% interval 62 to 98%  [line6-2]
          check: broken when npm runs, kept when pnpm runs
          counted from 2026-03-02 (date written in the heading)
          breaches in 1 of 10 sessions
          sessions/s01.jsonl:7  npm install
```

세션 기록(`~/.claude/projects`)은 읽기만 하고, 아무것도 밖으로 보내지 않습니다. `dajim-result.json`에는 세션에서 뽑은 짧은 글이 들어가니 git에 올리지 마세요. `--counts`를 붙이면 숫자만 나옵니다.

## 잴 수 있는 규칙

- 메시지, 파일, 커밋에 나오면 안 되는 문자와 표현, 꼭 있어야 하는 표현
- 쓰면 안 되는 명령, 다른 명령 대신 써야 하는 명령
- 건드리면 안 되는 파일
- 먼저 하거나 나중에 해야 하는 일(커밋 전 테스트, 끝나면 폴더 열기), 고치기 전에 읽기
- 답변 언어(한국어, 영어)와 길이

조건이 붙은 줄("요청하면", "없으면")과 그 밖의 줄은 짐작하지 않고 "재지 않음"으로 따로 적습니다.

## 세는 방법

- 코드, 백틱, 큰따옴표, 인용 안의 글은 위반으로 세지 않고, 그런 경우가 몇 번인지 알려 줍니다.
- 규칙은 파일에 들어간 때부터 셉니다. git 기록, 글에 적힌 날짜, 파일을 마지막으로 고친 때 순서로 찾고 무엇을 썼는지 밝힙니다.
- 세션 뒤쪽이나 압축 뒤에 더 자주 어겼다는 말은 숫자가 받쳐 줄 때만 합니다.
- `claude -p`나 SDK로 시작한 세션은 지침 파일을 읽지 않았을 수 있어 뺍니다. 기록에 남은 표시로 가려내는데, 옛 버전의 기록에는 표시가 없을 수 있습니다. `--headless`로 넣을 수 있습니다.

## 자주 어기는 규칙

`dajim hook 규칙이름`은 그 규칙을 강제하는 훅 설정을 출력합니다. 설치하지는 않습니다. `.claude/settings.json`에 직접 옮겨 넣으면 됩니다.

## 한계

- Claude Code 기록만 읽고, 하위 에이전트가 한 일은 세지 않습니다.
- 대화 중에 허락한 예외는 알 수 없습니다.
- 세션이 적으면 구간이 조금 좁게 나옵니다. 모의실험에서 세션 8개일 때 참값을 92%, 30개일 때 95% 담았습니다.
- 직접 쓴 `pattern`이 모두 합해 20초를 넘기면 `measure`가 멈추고 규칙 이름을 알려 줍니다.
- 테스트는 실행했는지만 보고 통과했는지는 보지 않습니다.
- 세션 뒤쪽 메시지는 요약처럼 성격이 다른 글이 많습니다. 앞뒤 차이가 규칙을 잊었다는 증거는 아닙니다.

짝이 되는 도구 [deoreo](https://github.com/hyeonjoong/deoreo)는 어떤 줄이 필요한지 실험으로 가리고, dajim은 실제로 지켰는지 셉니다. MIT 라이선스.
