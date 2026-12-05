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
| Автоматизовані тести `pytest` | 129 (8 — сценарії GUI зі справжнім процесом ядра); локально 128 пройдено, 1 пропущено (перевірка DACL — лише Windows), ≈ 4 хв на 2 ядрах; у CI — Ubuntu 24.04 і Windows Server 2025 |
| Вимоги з автоматизованим тестом | 83 з 95 |
| Вимоги з тестом або задокументованою інспекцією | 95 з 95 (100 %, [SRS-NFR-QUAL-04](../srs.md#srs-nfr-qual-04)) |
| Покриття рядків (`pytest-cov`) | 83 % загалом (поріг CI 80 %, ціль ≥ 70 %); ядро і статистика `mcunc.domain` — 95 % (поріг CI 85 %) ([SRS-NFR-QUAL-01](../srs.md#srs-nfr-qual-01)) |
| Статичний аналіз ([SRS-NFR-QUAL-02](../srs.md#srs-nfr-qual-02)) | Radon: 0 функцій із цикломатичною складністю > 10 (`src/mcunc`, `tools`; згенерований код protobuf виключено); `ruff` (зокрема C901 ≤ 10): 0 зауважень; `mypy --strict` для всього пакета (59 модулів): 0 помилок; `lint-imports`: 3 з 3 контрактів шарів; Bandit: 0 зауважень |
| Безпека залежностей і секрети ([SRS-NFR-SEC-02](../srs.md#srs-nfr-sec-02)) | `pip-audit` за `requirements.lock`: 0 вразливостей; Trivy fs і Trivy image (`mcunc:scan`, Debian 13.8): 0 CRITICAL; gitleaks: витоків секретів в історії не знайдено |

## Нефункціональні вимоги: виміряні значення

| Вимога | Ціль | Виміряно | Метод |
| --- | --- | --- | --- |
| [SRS-NFR-PERF-01](../srs.md#srs-nfr-perf-01) | 10^6 траєкторій M2, RK4 0,05 с, *P* = 2: ≤ 60 с | 20 запусків: медіана 33,4 с, p95 35,1 с, максимум 44,2 с (один запуск збігся зі збиранням PyInstaller на тій самій машині); *K* = 10^4, збереження вибірок увімкнено | `tools/bench_perf.py --perf01 --repeats 20`, сирі дані — [perf01_2026-12-05.json](./perf01_2026-12-05.json) |
| [SRS-NFR-PERF-02](../srs.md#srs-nfr-perf-02) | прискорення *P* = 2 відносно *P* = 1 ≥ 1,8× | 1,84× (медіани 11,80 с → 6,41 с; 5 пар прогонів, що чергуються; 2·10^5 траєкторій, той самий код і *K*) | `tools/bench_perf.py --perf02`; базова лінія — чанкований прогін на *P* = 1 (зауваження ADR-001); поодинокі прогони на 2-ядерній ВМ розкидаються від 1,69× до 2,49× через шум *P* = 1, тому звітується відношення медіан, сирі дані — [perf02_03_2026-12-05.json](./perf02_03_2026-12-05.json) |
| [SRS-NFR-PERF-03](../srs.md#srs-nfr-perf-03) | Соболь, *d* = 8, *n* = 2^15: ≤ 60 с | 10,0 с (327 680 оцінювань M2, *P* = 2) | `tools/bench_perf.py --perf03` |
| [SRS-NFR-PERF-04](../srs.md#srs-nfr-perf-04) | скасування ≤ 2 с | ≤ 0,15 с (10 повторів, 2 робочі процеси) | `test_cancel_within_two_seconds_without_orphans` |
| [SRS-NFR-RES-01](../srs.md#srs-nfr-res-01) | сумарний RSS при *N* = 10^6, *P* = 2: ≤ 1 ГБ | 823,5 МіБ (пік за 20 запусків, ядро + 2 робочі процеси) | psutil, кожні 0,2 с, `tools/bench_perf.py` |
| [SRS-NFR-RES-02](../srs.md#srs-nfr-res-02) | 0 осиротілих процесів | 0 після завершення, скасування, аварії робочого процесу і `SIGKILL` ядра | `test_no_orphan_processes_after_engine_close`, `test_workers_exit_when_engine_killed` |
| [SRS-NFR-REL-02](../srs.md#srs-nfr-rel-02) | аварія робочого процесу → FAILED ≤ 5 с | ≤ 0,12 с | плагін з `os._exit`, `test_worker_crash_fails_run_within_five_seconds` |
| [SRS-NFR-REL-01](../srs.md#srs-nfr-rel-01) | `integrity_check = ok` після `SIGKILL` | 100 з 100 (`MCUNC_REL01_ITERATIONS=100`); кожен `SIGKILL` переривав активний запис — кількість зафіксованих запусків зростала після кожної ітерації (усього 3068); у CI для PR — 20 ітерацій | `tests/kill_writer.py`, `test_integrity_after_sigkill_during_writes` |
| [SRS-NFR-UI-01](../srs.md#srs-nfr-ui-01) | p95 затримки event loop ≤ 100 мс | 0,8 мс (159 тактів таймера 20 мс від натискання «Запустити» до відкриття результатів запуску 4·10^4 траєкторій) | `test_run_results_sensitivity_bundle_and_event_loop_latency`, `pytest-qt`, offscreen |
| [SRS-NFR-ACC-01](../srs.md#srs-nfr-acc-01) | відносна похибка дальності RK4 ≤ 10^-4 | 2,4·10^-14 (сітка 8 × 8: *v*₀ 50…400 м/с, θ 10…80°) | порівняння M2 при *C_d* = 0 з M1 |
| [SRS-NFR-ACC-02](../srs.md#srs-nfr-acc-02) | δ ≤ 1 % для *y* = 2·*x*₁ − 3·*x*₂, *N* = 10^6 | δ = 0,068 % (*r* = 0,4) | `test_gum_vs_mc_linear_model_n_1e6` |
| [SRS-NFR-ACC-03](../srs.md#srs-nfr-acc-03) | покриття 95 % ДІ: 93–97 % | 95,2 % (1000 повторів по 200 траєкторій M1) | `test_ci_coverage_m1_1000_repeats` |
| [SRS-NFR-ACC-04](../srs.md#srs-nfr-acc-04) | похибка індексів Соболя на Ishigami ≤ 0,03 | 6,2·10^-5 (*n* = 2^15, скрембльована послідовність Соболя; центровані оцінювачі, 2.8.6, п. 9) | `test_sobol_ishigami_n_2_15` |
| [SRS-NFR-ACC-05](../srs.md#srs-nfr-acc-05) | відхилення Спірмена ≤ 0,005 | 4,7·10^-4 (3 пари, *N* = 10^6) | `test_gaussian_copula_spearman` |
| [SRS-NFR-ACC-06](../srs.md#srs-nfr-acc-06) | похибка густини ISA ≤ 10^-3 | 4,2·10^-4 (0, 5, 10, 11, 15, 20 км) | `test_isa_density_against_table` |
| [SRS-NFR-REPR-01](../srs.md#srs-nfr-repr-01) | бітова ідентичність при *P* ∈ {1, 2, 4} | 40 з 40 дайджестів SHA-256 і `numpy.array_equal` вибірок збігаються | `test_bitwise_identical_for_p_1_2_4` |
| [SRS-NFR-REPR-02](../srs.md#srs-nfr-repr-02) | повтор за seed з БД — бітово ідентичний | `reproductionMatch = true`, зокрема для адаптивного *N* | `test_reproduce_run_bitwise` |
| [SRS-NFR-ROB-01](../srs.md#srs-nfr-rob-01) | ≥ 10^4 некоректних запитів без необроблених винятків | 10 000 згенерованих Hypothesis кадрів JSON-RPC, 0 винятків | `test_fuzz_no_unhandled_exceptions` |
| [SRS-NFR-SEC-05](../srs.md#srs-nfr-sec-05) | 0 спроб мережевого з'єднання | `pytest-socket --disable-socket` для всього набору; ядро не імпортує мережевих модулів | `test_network_disabled_in_test_suite` |

## Обмеження і відкриті питання

- [SRS-NFR-QUAL-03](../srs.md#srs-nfr-qual-03): job `sonarcloud` у `security.yml` виконує аналіз SonarQube Cloud з очікуванням Quality Gate, але потребує одноразового налаштування власником репозиторію: імпорт проєкту на sonarcloud.io (організація `artempetrakovskyi`, ключ `ArtemPetrakovskyi_F2-diploma-project`, як у `sonar-project.properties`) і секрет репозиторію `SONAR_TOKEN`. До того job лише повідомляє, що аналіз пропущено; роль статичного аналізу виконують Radon, `ruff`, `mypy --strict`, Bandit і `import-linter`.
- [SRS-NFR-PORT-01](../srs.md#srs-nfr-port-01): набір проходить в CI на Ubuntu 24.04 і Windows Server 2025; у Windows пропускаються тести з `SIGKILL` і POSIX-правами (їх перевірки виконуються в Ubuntu), у Linux — перевірка DACL каталогу плагінів (лише Windows). Збірка `MCUncertainty.exe` перевіряється в CI димовими тестами: CLI з пулом *P* = 2, ядро в режимі `serve`, повний сценарій GUI.
- [SRS-NFR-SEC-04](../srs.md#srs-nfr-sec-04): у Windows каталог плагінів і allow-list відхиляються, якщо DACL надає право запису групам Everyone, Authenticated Users, BUILTIN\Users, Guests або INTERACTIVE (модуль `mcunc.bootstrap.winacl`), що відповідає POSIX-умові «не доступний на запис групі й іншим».
- [SRS-NFR-DEPL-01](../srs.md#srs-nfr-depl-01): конвеєр pull request (статичний аналіз, тести на двох ОС, Docker-образ, SBOM) виконується паралельно за ≈ 4,5 хв (≤ 10 хв); збірка застосунку для Windows виконується в окремому паралельному job і до цього показника не входить.
- Плагіни розподілів і методів чутливості (SRS-FUN-10, SRS-FUN-11) реєструються в `PluginRegistry` і використовуються доменом, але контракт `mcunc.v1` не має поля для їх вибору через RPC; розширення контракту — наступна мінорна версія API.
