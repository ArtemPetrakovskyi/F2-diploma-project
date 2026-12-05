# F2-diploma-project

Розробка модульної програмної системи оцінювання невизначеності вимірювань та розсіювання траєкторій методом Монте-Карло для навчальних задач зовнішньої балістики.

**Monte Carlo Uncertainty System (`mcunc`)** поширює невизначеність вхідних величин (JCGM 101:2008), порівнює результат із законом поширення невизначеностей GUM (JCGM 100:2008), обчислює індекси чутливості та розсіювання точки падіння. Обчислення паралельні й бітово відтворювані за кореневим seed.

## Можливості

- Моделі руху: **M1** — вакуум, аналітичний розв'язок; **M2** — квадратичний опір, сталий вітер; **M3** — атмосфера ISA, *C_d*(M), профіль вітру. Нова модель додається плагіном без змін ядра (`examples/plugins/m4_linear_drag.py`).
- Інтегрування RK4 і Dormand–Prince 5(4); точка падіння — корінь полінома Ерміта з уточненням Ньютоном (похибка дальності 2,4·10⁻¹⁴ відносно аналітики).
- Розподіли: нормальний, рівномірний, трикутний, усічений нормальний, логнормальний, Вейбула, емпіричний; кореляції — гауссова копула.
- Паралельний Монте-Карло (`ProcessPoolExecutor`, `spawn`) з адаптивним *N*, скасуванням, обробкою аварій; результат однаковий при *P* = 1, 2, 4.
- Аналіз: статистики, квантилі, найкоротший інтервал охоплення, інтервали Стьюдента і bootstrap, еліпс розсіювання, тести нормальності, криві збіжності, індекси Соболя, SRC, one-at-a-time, валідація проти GUM.
- SQLite (WAL, міграції), JSON-RPC 2.0 через stdio, CLI, звіти PDF / HTML / CSV, журнал JSON Lines.
- Desktop GUI (PySide6): редактор експерименту з кореляційною матрицею, запуск із живим прогресом, результати (гістограма, еліпси розсіювання, збіжність, таблиці, MC проти GUM), tornado-діаграми чутливості, пучок траєкторій, історія, порівняння запусків, світла і темна теми.

## Встановлення і запуск

**Готова збірка для Windows 10/11 x64** (Python не потрібен): архів `MCUncertainty-windows-x64.zip` збирає CI (`ci.yml`, job `windows-app`): *Actions → CI → запуск для потрібного коміту → Artifacts → MCUncertainty-windows-x64* (зберігається 30 днів). Розпакуйте й запустіть `MCUncertainty.exe`; поруч лежить консольний `mcunc.exe` — він же обчислювальне ядро, яке GUI запускає без вікна консолі. Перед публікацією архіву CI перевіряє обидва виконувані файли димовими тестами.

**З вихідного коду** (Python 3.13 x64, перевірено у Windows 11 і Ubuntu 24.04):

```bash
python -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-dev.lock   # Windows: .venv\Scripts\python
.venv/bin/python -m pip install --no-deps -e .
.venv/bin/python -m mcunc.gui.app                                           # GUI
```

Те саме одним кроком: `run_gui.bat` (Windows) або `./run_gui.sh` (Linux / macOS) — перший запуск створює `.venv`.

У PyCharm: *File → Open* (каталог репозиторію) → *Settings → Project → Python Interpreter → Add Interpreter → Virtualenv* (Python 3.13) → у терміналі PyCharm виконати два рядки `pip install` вище → конфігурація запуску *Run → Edit Configurations → + Python*, *Module name* = `mcunc.gui.app`.

Лише ядро без GUI: `python -m pip install --require-hashes -r requirements.lock && python -m pip install --no-deps -e .`.

## Швидкий старт

```bash
# Запуск експерименту з файлу ProtoJSON (еталонний набір d = 8, адаптивне N за ε = 1 м)
mcunc --access-mode guest run --experiment examples/m2_reference.json --print-result

# Профіль користувача: збереження, відтворення за seed, GUM, звіти
mcunc run --experiment examples/m2_reference.json --seed 42 > run.json
NAME=$(python -c "import json; print(json.load(open('run.json'))['name'])")
mcunc reproduce "$NAME"            # reproductionMatch: true — бітовий збіг
mcunc validate "$NAME"             # таблиця u_GUM, u_MC, δ
mcunc export "$NAME" --format pdf --out "$PWD"

# Графічний інтерфейс (запускає ядро дочірнім процесом); --user — одразу в режимі «Користувач»
mcunc-gui --user
```

Коди завершення CLI: 0 — успіх; 2 — некоректні аргументи; 3 — запуск FAILED або CANCELLED; 4 — NOT_FOUND / FAILED_PRECONDITION / PERMISSION_DENIED; 70 — внутрішня помилка.

Плагін моделі: `mcunc plugin trust examples/plugins/m4_linear_drag.py`, далі `mcunc --plugins-dir examples/plugins info`.

## Архітектура в коді

Модульний моноліт із гексагональною архітектурою ([Розділ 2](docs/2_design.md)). Межі шарів перевіряє `import-linter` (контракти в `pyproject.toml`).

| Шар (2.3.1) | Пакет | Компоненти |
| --- | --- | --- |
| Inbound | `mcunc.inbound` | `RpcServer` (JSON-RPC 2.0 / stdio), `CliController` |
| Middleware | `mcunc.middleware` | `RequestValidator` (protovalidate + серверні перевірки), `AccessPolicyGuard`, `CommandBus`, `GlobalErrorHandler` |
| Application | `mcunc.application` | `RunExperimentUseCase`, `ReproduceExperimentUseCase`, `ValidateAgainstGumUseCase`, `ExportReportUseCase`, `ExperimentCatalogService`, `RunQueryService`, `ProgressPublisher`, порти |
| Domain | `mcunc.domain` | `MonteCarloCoordinator` (A1), `OdeIntegrators` (A2), `GumValidator` (A3), `TrajectoryModels`, `SampleGenerator`, `SeedManager`, `StatisticsAnalyzer`, `SensitivityAnalyzer`, `PluginRegistry` |
| Outbound | `mcunc.adapters` | `ProcessPoolExecutorAdapter`, робочий процес, `SqliteExperimentRepository`, `ReportRenderers`, `StructuredLogger` |
| Bootstrap | `mcunc.bootstrap` | `CompositionRoot`, `PluginLoader` |
| Desktop GUI | `mcunc.gui`, `mcunc.readmodel` | клієнт IF-A, читання БД у режимі `mode=ro` |

Контракти: [`docs/api`](docs/api) (proto3 + protovalidate), код згенеровано в `src/mcunc/v1` (`python tools/gen_proto.py`). Схема БД: [`docs/data/schema.sql`](docs/data/schema.sql) і міграції [`docs/data/migrations`](docs/data/migrations).

## Перевірка

```bash
QT_QPA_PLATFORM=offscreen python -m pytest --cov     # 129 тестів, мережа заборонена (pytest-socket)
ruff check src tests tools && mypy && lint-imports && bandit -c pyproject.toml -r src
radon cc -s -n C src/mcunc tools --exclude "src/mcunc/v1/*"   # порожній вивід: усі функції CC ≤ 10
python tools/check_traceability.py                   # 95 з 95 вимог SRS мають перевірку
python tools/bench_perf.py --all                     # SRS-NFR-PERF-01…03, SRS-NFR-RES-01
```

Результати: [звіт верифікації NFR](docs/verification/nfr_report.md), [матриця трасування](docs/verification/traceability.md).

## Документація

- [Пояснювальна записка: Розділи 1–2 (.docx)](docs/F2_Diploma_Sections_1-2.docx)
- [Посібник користувача Desktop GUI](docs/user_guide.md)
- [Розділ 2. Проєктування архітектури](docs/2_design.md)
- [Специфікація вимог (SRS)](docs/srs.md)
- [ADR-001](docs/adr/0001-choice-of-technology.md)
- [Thesis Proposal](docs/proposal.md)

Якість документації перевіряє `markdownlint`, коду — `ci.yml` (статичний аналіз, тести на Ubuntu і Windows, Docker-образ без root, SBOM CycloneDX, збірка й димові тести `MCUncertainty.exe`); безпеку — `security.yml` (Trivy fs і image, gitleaks, SonarQube Cloud за наявності `SONAR_TOKEN`) і Dependabot; бенчмарки NFR — `nightly.yml`.
