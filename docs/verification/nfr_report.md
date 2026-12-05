# Звіт верифікації реалізації: функціональні та нефункціональні вимоги

Звіт фіксує результати перевірки програмної системи `mcunc` 0.1.0 (каталог `src/mcunc`) проти [SRS](../srs.md). Повна матриця «вимога → тест або інспекція» — [traceability.md](./traceability.md), її генерує `tools/check_traceability.py`.

## Середовище вимірювань

| Параметр | Значення | Референсна конфігурація (SRS, розділ 0) |
| --- | --- | --- |
| CPU | 2 ядра (2 логічні процесори) | 2 ядра |
| RAM | 7,8 ГіБ | 8 ГБ |
| ОС | Linux x86_64, glibc 2.39 | Ubuntu 24.04 LTS |
| Python / NumPy / SciPy | 3.13.18 / 2.5.3 / 1.18.1 | 3.13 / 2.5 / — |
| Дата | 2026-12-05 | — |

## Тестовий набір

| Показник | Значення |
| --- | --- |
| Автоматизовані тести `pytest` | 120, усі пройдено локально (≈ 3 хв на 2 ядрах) і в CI на Ubuntu 24.04 та Windows Server 2025 |
| Вимоги з автоматизованим тестом | 82 з 95 |
| Вимоги з тестом або задокументованою інспекцією | 95 з 95 (100 %, [SRS-NFR-QUAL-04](../srs.md#srs-nfr-qual-04)) |
| Покриття рядків (`pytest-cov`) | 84 % загалом; доменний шар `mcunc.domain` 85–99 % за модулями ([SRS-NFR-QUAL-01](../srs.md#srs-nfr-qual-01)) |
| Статичний аналіз | `ruff` (зокрема C901 ≤ 12): 0 зауважень; `mypy --strict` для `mcunc.domain`: 0 помилок; `lint-imports`: 3 з 3 контрактів шарів дотримано; Bandit: 0 зауважень |

## Нефункціональні вимоги: виміряні значення

| Вимога | Ціль | Виміряно | Метод |
| --- | --- | --- | --- |
| [SRS-NFR-PERF-01](../srs.md#srs-nfr-perf-01) | 10^6 траєкторій M2, RK4 0,05 с, *P* = 2: ≤ 60 с | 33,1 / 33,8 / 34,1 с (3 запуски; *K* = 10^4, збереження вибірок увімкнено) | `tools/bench_perf.py --perf01`; 20 запусків — у nightly-конвеєрі |
| [SRS-NFR-PERF-02](../srs.md#srs-nfr-perf-02) | прискорення *P* = 2 відносно *P* = 1 ≥ 1,8× | 1,85× (11,92 с → 6,46 с; 2·10^5 траєкторій, той самий код і *K*) | `tools/bench_perf.py --perf02`; базова лінія коректна: чанкований прогін на *P* = 1 (зауваження ADR-001) |
| [SRS-NFR-PERF-03](../srs.md#srs-nfr-perf-03) | Соболь, *d* = 8, *n* = 2^15: ≤ 60 с | 10,2 с (327 680 оцінювань M2) | `tools/bench_perf.py --perf03` |
| [SRS-NFR-PERF-04](../srs.md#srs-nfr-perf-04) | скасування ≤ 2 с | ≤ 0,15 с (10 повторів, 2 робочі процеси) | `test_cancel_within_two_seconds_without_orphans` |
| [SRS-NFR-RES-01](../srs.md#srs-nfr-res-01) | сумарний RSS при *N* = 10^6, *P* = 2: ≤ 1 ГБ | 814 МіБ (пік, ядро + 2 робочі процеси) | psutil, кожні 0,2 с, `tools/bench_perf.py` |
| [SRS-NFR-RES-02](../srs.md#srs-nfr-res-02) | 0 осиротілих процесів | 0 після завершення, скасування, аварії робочого процесу і `SIGKILL` ядра | `test_no_orphan_processes_after_engine_close`, `test_workers_exit_when_engine_killed` |
| [SRS-NFR-REL-02](../srs.md#srs-nfr-rel-02) | аварія робочого процесу → FAILED ≤ 5 с | ≤ 0,12 с | плагін з `os._exit`, `test_worker_crash_fails_run_within_five_seconds` |
| [SRS-NFR-REL-01](../srs.md#srs-nfr-rel-01) | `integrity_check = ok` після `SIGKILL` | 20 з 20 (PR), 100 з 100 (nightly) | `tests/kill_writer.py` |
| [SRS-NFR-UI-01](../srs.md#srs-nfr-ui-01) | p95 затримки event loop ≤ 100 мс | 0,7 мс (122 такти таймера 20 мс під час запуску 4·10^4 траєкторій) | `pytest-qt`, offscreen |
| [SRS-NFR-ACC-01](../srs.md#srs-nfr-acc-01) | відносна похибка дальності RK4 ≤ 10^-4 | 2,4·10^-14 (сітка 8 × 8: *v*₀ 50…400 м/с, θ 10…80°) | порівняння M2 при *C_d* = 0 з M1 |
| [SRS-NFR-ACC-02](../srs.md#srs-nfr-acc-02) | δ ≤ 1 % для *y* = 2·*x*₁ − 3·*x*₂, *N* = 10^6 | δ = 0,068 % (*r* = 0,4) | `test_gum_vs_mc_linear_model_n_1e6` |
| [SRS-NFR-ACC-03](../srs.md#srs-nfr-acc-03) | покриття 95 % ДІ: 93–97 % | 95,2 % (1000 повторів по 200 траєкторій M1) | `test_ci_coverage_m1_1000_repeats` |
| [SRS-NFR-ACC-04](../srs.md#srs-nfr-acc-04) | похибка індексів Соболя на Ishigami ≤ 0,03 | 6,2·10^-5 (*n* = 2^15, скрембльована послідовність Соболя) | `test_sobol_ishigami_n_2_15` |
| [SRS-NFR-ACC-05](../srs.md#srs-nfr-acc-05) | відхилення Спірмена ≤ 0,005 | 4,7·10^-4 (3 пари, *N* = 10^6) | `test_gaussian_copula_spearman` |
| [SRS-NFR-ACC-06](../srs.md#srs-nfr-acc-06) | похибка густини ISA ≤ 10^-3 | 4,2·10^-4 (0, 5, 10, 11, 15, 20 км) | `test_isa_density_against_table` |
| [SRS-NFR-REPR-01](../srs.md#srs-nfr-repr-01) | бітова ідентичність при *P* ∈ {1, 2, 4} | 40 з 40 дайджестів SHA-256 і `numpy.array_equal` вибірок збігаються | `test_bitwise_identical_for_p_1_2_4` |
| [SRS-NFR-REPR-02](../srs.md#srs-nfr-repr-02) | повтор за seed з БД — бітово ідентичний | `reproductionMatch = true`, зокрема для адаптивного *N* | `test_reproduce_run_bitwise` |
| [SRS-NFR-ROB-01](../srs.md#srs-nfr-rob-01) | ≥ 10^4 некоректних запитів без необроблених винятків | 10 000 згенерованих Hypothesis кадрів JSON-RPC, 0 винятків | `test_fuzz_no_unhandled_exceptions` |
| [SRS-NFR-SEC-05](../srs.md#srs-nfr-sec-05) | 0 спроб мережевого з'єднання | `pytest-socket --disable-socket` для всього набору; ядро не імпортує мережевих модулів | `test_network_disabled_in_test_suite` |

## Обмеження і відкриті питання

- [SRS-NFR-QUAL-02](../srs.md#srs-nfr-qual-02): `mypy --strict` виконується для доменного шару; для адаптерів і прикладного шару строгі типи ще не досягнуто (здебільшого типи згенерованих повідомлень protobuf).
- [SRS-NFR-QUAL-03](../srs.md#srs-nfr-qual-03): SonarQube не підключено (потребує сервера); його роль виконують `ruff`, `mypy`, Bandit та `import-linter` у CI.
- [SRS-NFR-PORT-01](../srs.md#srs-nfr-port-01): набір проходить в CI на Ubuntu 24.04 і Windows Server 2025; у Windows тести з `SIGKILL` і POSIX-правами пропускаються (3 тести), а відповідні перевірки виконуються в Ubuntu.
- [SRS-NFR-DEPL-01](../srs.md#srs-nfr-depl-01): конвеєр pull request (статичний аналіз, тести на двох ОС, Docker-образ, SBOM) виконується паралельно за ≈ 4,5 хв (≤ 10 хв).
- Плагіни розподілів і методів чутливості (SRS-FUN-10, SRS-FUN-11) реєструються в `PluginRegistry` і використовуються доменом, але контракт `mcunc.v1` не має поля для їх вибору через RPC; розширення контракту — наступна мінорна версія API.
