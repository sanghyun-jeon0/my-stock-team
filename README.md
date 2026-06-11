# my-stock-team

장기 가치투자 관점의 **종목 리서치 팀**을 Claude Code 플러그인으로 묶은 패키지입니다.
역할별 애널리스트 서브에이전트 5종 + 리서치 파이프라인 커맨드 + PPTX 리포트 스킬을 제공합니다.

## 구성

```
my-stock-team/
├── .claude-plugin/
│   ├── plugin.json         # 플러그인 매니페스트 (name: my-stock-team, v1.0.0)
│   └── marketplace.json    # 설치 카탈로그
├── agents/                 # 역할별 애널리스트 5종
│   ├── fundamental-analyst-dart.md   # ② 재무 (DART K-IFRS)
│   ├── market-technical-analyst.md   # ③ 차트 (FinanceDataReader)
│   ├── news-sentiment-analyst.md     # 뉴스·심리 (웹서치)
│   ├── risk-manager-analyst.md       # ④ 리스크 (세 결과 종합 + pykrx)
│   └── report-quality-auditor.md     # 품질 검증 게이트
├── commands/
│   └── research.md         # /research <종목명> — 전체 파이프라인 실행
└── skills/
    └── report-pptx/        # reports/{종목}.md → 디자인된 reports/{종목}.pptx
        ├── SKILL.md
        └── build.py
```

## 설치

```
/plugin marketplace add <이 저장소 경로 또는 URL>
/plugin install my-stock-team@stock-team-marketplace
```

## 사용

```
/research 삼성전자
```

데이터 수집 → 분석가 병렬 → 리스크 종합 → 리드 편집(reports/삼성전자.md) →
품질 검증(통과까지) → PPTX(reports/삼성전자.pptx) 순으로 진행됩니다.

PPTX만 따로 만들려면 `report-pptx` 스킬을 호출하거나:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/report-pptx/build.py" "삼성전자"
```

## 사전 요건

- Python 패키지: `python-pptx`, `matplotlib`(차트), 국내 데이터용 `finance-datareader`, `pykrx`.
  - `pip install python-pptx matplotlib finance-datareader pykrx`
- **DART API 키**: 국내 종목 재무·공시는 [Open DART](https://opendart.fss.or.kr) 키가 필요합니다.
  환경변수 `DART_KEY`로 **각자 설정**하세요. (이 플러그인에는 어떤 비밀값도 포함되지 않습니다.)

## 가드레일

모든 수치에 출처·기준일 표기, 출처 없는 수치 금지(미확인/확인 불가 표기),
투자행동 단정 금지(판단 근거까지만), 첫머리 학습용 고지 + 끝 출처 목록.
자세한 규칙은 `commands/research.md` 참조.
