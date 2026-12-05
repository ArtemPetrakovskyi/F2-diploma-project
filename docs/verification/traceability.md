# Матриця трасування вимог SRS → перевірки

Згенеровано скриптом `tools/check_traceability.py` (SRS-NFR-QUAL-04).

Вимог: 95; мають автоматизований тест: 83; мають перевірку (тест або інспекцію): 95 (100 %)

| Вимога | Автоматизовані тести | Інспекція / конвеєр |
| --- | --- | --- |
| SRS-FUN-01 | `test_models.py::test_m1_analytic_solution` | — |
| SRS-FUN-02 | `test_models.py::test_m2_drag_reduces_range_and_wind_deflects` | — |
| SRS-FUN-03 | `test_models.py::test_isa_density_against_table`<br>`test_models.py::test_m3_isa_and_wind_profile` | — |
| SRS-FUN-04 | `test_models.py::test_m3_cd_mach_table_interpolation` | — |
| SRS-FUN-05 | `test_models.py::test_m3_isa_and_wind_profile` | — |
| SRS-FUN-06 | `test_models.py::test_rk4_range_error_against_m1_on_grid` | — |
| SRS-FUN-07 | `test_models.py::test_dopri5_adaptive_matches_analytic`<br>`test_models.py::test_dopri5_agrees_with_rk4_for_drag` | — |
| SRS-FUN-08 | `test_models.py::test_rk4_range_error_against_m1_on_grid`<br>`test_models.py::test_hermite_root_three_newton_iterations`<br>`test_models.py::test_impact_plane_height` | — |
| SRS-FUN-09 | `test_plugins_security.py::test_example_plugin_model_runs_in_worker_processes`<br>`test_plugins_security.py::test_linear_plugin_in_sequential_engine` | — |
| SRS-FUN-10 | `test_plugins_security.py::test_distribution_and_sensitivity_plugins_register` | — |
| SRS-FUN-11 | `test_plugins_security.py::test_distribution_and_sensitivity_plugins_register`<br>`test_sensitivity_gum.py::test_sobol_and_oat_runs_through_engine` | — |
| SRS-FUN-12 | `test_plugins_security.py::test_plugin_not_in_allow_list_rejected` | — |
| SRS-FUN-13 | `test_plugins_security.py::test_plugin_missing_port_method_message` | — |
| SRS-FUN-14 | `test_sampling.py::test_marginals_ks` | — |
| SRS-FUN-15 | `test_sampling.py::test_empirical_inverse_cdf` | — |
| SRS-FUN-16 | `test_sampling.py::test_gaussian_copula_spearman` | — |
| SRS-FUN-17 | `test_rpc.py::test_correlation_not_positive_definite`<br>`test_sampling.py::test_correlation_matrix_rejected` | — |
| SRS-FUN-18 | `test_sampling.py::test_invalid_parameters_message_names_parameter_and_range`<br>`test_sampling.py::test_normal_parameters_property` | — |
| SRS-FUN-19 | `test_engine.py::test_n_range_and_seed_returned` | — |
| SRS-FUN-20 | `test_engine.py::test_bitwise_identical_for_p_1_2_4` | — |
| SRS-FUN-21 | `test_engine.py::test_bitwise_identical_for_p_1_2_4`<br>`test_engine.py::test_pool_reused_between_runs_same_workers`<br>`test_rpc.py::test_serve_with_process_pool_survives_runs` | — |
| SRS-FUN-22 | `test_engine.py::test_bitwise_identical_for_p_1_2_4`<br>`test_sampling.py::test_chunk_streams_depend_only_on_index` | — |
| SRS-FUN-23 | `test_engine.py::test_n_range_and_seed_returned`<br>`test_sampling.py::test_root_seed_range` | — |
| SRS-FUN-24 | `test_engine.py::test_cancel_within_two_seconds_without_orphans`<br>`test_gui.py::test_cancel_from_gui` | — |
| SRS-FUN-25 | `test_engine.py::test_adaptive_n_grows_planned_chunks`<br>`test_engine.py::test_coordinator_progress_events_monotonic`<br>`test_rpc.py::test_serve_over_stdio_with_notifications` | — |
| SRS-FUN-26 | `test_engine.py::test_adaptive_n_grows_planned_chunks`<br>`test_engine.py::test_adaptive_target_unreachable_stops_at_n_max`<br>`test_engine.py::test_coordinator_adaptive_rule` | — |
| SRS-FUN-27 | `test_engine.py::test_failure_rate_exceeded`<br>`test_engine.py::test_small_failure_fraction_is_excluded_and_reported`<br>`test_models.py::test_negative_elevation_and_unreachable_plane`<br>`test_models.py::test_step_limit_and_nonfinite_state_mark_failed` | — |
| SRS-FUN-28 | `test_engine.py::test_failure_rate_exceeded` | — |
| SRS-FUN-29 | `test_engine.py::test_worker_crash_fails_run_within_five_seconds`<br>`test_engine.py::test_chunk_timeout` | — |
| SRS-FUN-30 | `test_statistics.py::test_summary_matches_reference_implementations` | — |
| SRS-FUN-31 | `test_statistics.py::test_summary_matches_reference_implementations` | — |
| SRS-FUN-32 | `test_statistics.py::test_summary_matches_reference_implementations`<br>`test_statistics.py::test_quantiles_monotone` | — |
| SRS-FUN-33 | `test_statistics.py::test_shortest_coverage_interval` | — |
| SRS-FUN-34 | `test_statistics.py::test_student_interval` | — |
| SRS-FUN-35 | `test_statistics.py::test_bootstrap_interval_close_to_student` | — |
| SRS-FUN-36 | `test_statistics.py::test_dispersion_ellipse` | — |
| SRS-FUN-37 | `test_statistics.py::test_normality_tests` | — |
| SRS-FUN-38 | `test_statistics.py::test_ci_coverage_m1_1000_repeats` | — |
| SRS-FUN-39 | `test_gui.py::test_sobol_run_from_gui`<br>`test_sensitivity_gum.py::test_sobol_ishigami_n_2_15`<br>`test_sensitivity_gum.py::test_sobol_indices_invariant_to_output_shift`<br>`test_sensitivity_gum.py::test_sobol_and_oat_runs_through_engine` | — |
| SRS-FUN-40 | `test_sensitivity_gum.py::test_src_linear_model_matches_analytic` | — |
| SRS-FUN-41 | `test_sensitivity_gum.py::test_oat_linear_effects`<br>`test_sensitivity_gum.py::test_sobol_and_oat_runs_through_engine` | — |
| SRS-FUN-42 | `test_statistics.py::test_convergence_curve` | — |
| SRS-FUN-43 | `test_sensitivity_gum.py::test_gum_vs_mc_linear_model_n_1e6`<br>`test_sensitivity_gum.py::test_gum_step_respects_support_and_fixed_inputs`<br>`test_sensitivity_gum.py::test_derivative_failed` | — |
| SRS-FUN-44 | `test_sensitivity_gum.py::test_gum_vs_mc_linear_model_n_1e6`<br>`test_sensitivity_gum.py::test_gum_results_persisted_with_run` | — |
| SRS-FUN-45 | `test_sensitivity_gum.py::test_m1_analytic_reference_matches_mc` | — |
| SRS-FUN-46 | `test_repository.py::test_run_metadata_and_digests_stored` | — |
| SRS-FUN-47 | `test_repository.py::test_results_and_status_committed_together`<br>`test_sensitivity_gum.py::test_gum_results_persisted_with_run` | — |
| SRS-FUN-48 | `test_repository.py::test_run_metadata_and_digests_stored` | — |
| SRS-FUN-49 | `test_gui.py::test_compare_reproduce_and_history`<br>`test_repository.py::test_reproduce_run_bitwise`<br>`test_repository.py::test_reproduce_detects_digest_mismatch_and_incomplete_source` | — |
| SRS-FUN-50 | `test_repository.py::test_newer_schema_refused`<br>`test_repository.py::test_migration_v1_to_v2_preserves_fixture` | — |
| SRS-FUN-51 | `test_repository.py::test_guest_mode_does_not_touch_profile_db`<br>`test_rpc.py::test_reproduce_denied_in_guest_mode` | — |
| SRS-FUN-52 | `test_gui.py::test_experiment_editor_builds_reference_experiment` | — |
| SRS-FUN-53 | `test_gui.py::test_run_results_sensitivity_bundle_and_event_loop_latency` | — |
| SRS-FUN-54 | `test_gui.py::test_run_results_sensitivity_bundle_and_event_loop_latency`<br>`test_models.py::test_trajectory_sampling_ends_at_impact` | — |
| SRS-FUN-55 | `test_gui.py::test_compare_reproduce_and_history` | — |
| SRS-FUN-56 | `test_gui.py::test_run_results_sensitivity_bundle_and_event_loop_latency` | — |
| SRS-FUN-57 | `test_cli_reports.py::test_cli_run_reproduce_validate_export`<br>`test_cli_reports.py::test_cli_exit_codes` | — |
| SRS-FUN-58 | `test_cli_reports.py::test_cli_run_reproduce_validate_export`<br>`test_gui.py::test_export_report_and_theme` | — |
| SRS-FUN-59 | `test_cli_reports.py::test_cli_run_reproduce_validate_export` | — |
| SRS-FUN-60 | `test_cli_reports.py::test_cli_run_reproduce_validate_export` | — |
| SRS-FUN-61 | `test_cli_reports.py::test_json_lines_log_fields` | — |
| SRS-NFR-PERF-01 | — | Бенчмарк `tools/bench_perf.py --perf01` (nightly, VER-13); результат — docs/verification/nfr_report.md |
| SRS-NFR-PERF-02 | — | Бенчмарк `tools/bench_perf.py --perf02`: прискорення P = 2 відносно P = 1 за того самого K |
| SRS-NFR-PERF-03 | — | Бенчмарк `tools/bench_perf.py --perf03`: індекси Соболя, d = 8, n = 2^15 |
| SRS-NFR-PERF-04 | `test_engine.py::test_cancel_within_two_seconds_without_orphans` | — |
| SRS-NFR-UI-01 | `test_gui.py::test_run_results_sensitivity_bundle_and_event_loop_latency` | — |
| SRS-NFR-RES-01 | — | Бенчмарк `tools/bench_perf.py --perf01`: піковий сумарний RSS дерева процесів (psutil) |
| SRS-NFR-RES-02 | `test_engine.py::test_cancel_within_two_seconds_without_orphans`<br>`test_engine.py::test_worker_crash_fails_run_within_five_seconds`<br>`test_engine.py::test_no_orphan_processes_after_engine_close`<br>`test_engine.py::test_workers_exit_when_engine_killed` | — |
| SRS-NFR-ACC-01 | `test_models.py::test_rk4_range_error_against_m1_on_grid` | — |
| SRS-NFR-ACC-02 | `test_sensitivity_gum.py::test_gum_vs_mc_linear_model_n_1e6` | — |
| SRS-NFR-ACC-03 | `test_statistics.py::test_ci_coverage_m1_1000_repeats` | — |
| SRS-NFR-ACC-04 | `test_sensitivity_gum.py::test_sobol_ishigami_n_2_15` | — |
| SRS-NFR-ACC-05 | `test_sampling.py::test_gaussian_copula_spearman` | — |
| SRS-NFR-ACC-06 | `test_models.py::test_isa_density_against_table` | — |
| SRS-NFR-REPR-01 | `test_engine.py::test_bitwise_identical_for_p_1_2_4`<br>`test_engine.py::test_sequential_and_process_pool_agree` | — |
| SRS-NFR-REPR-02 | `test_repository.py::test_reproduce_run_bitwise` | — |
| SRS-NFR-SEC-01 | `test_plugins_security.py::test_sql_is_parameterized`<br>`test_repository.py::test_sql_injection_strings_stored_verbatim` | — |
| SRS-NFR-SEC-02 | — | CI: `pip-audit` за lock-файлом `requirements.lock` з хешами (ci.yml); Trivy fs і image, 0 CRITICAL (security.yml); Dependabot щотижня |
| SRS-NFR-SEC-03 | `test_plugins_security.py::test_no_eval_exec_in_package` | — |
| SRS-NFR-SEC-04 | `test_plugins_security.py::test_example_plugin_model_runs_in_worker_processes`<br>`test_plugins_security.py::test_plugin_not_in_allow_list_rejected`<br>`test_plugins_security.py::test_plugin_modified_after_trust_rejected`<br>`test_plugins_security.py::test_world_writable_plugin_dir_rejected`<br>`test_plugins_security.py::test_plugin_dir_writable_by_everyone_rejected_on_windows` | — |
| SRS-NFR-SEC-05 | `test_plugins_security.py::test_network_disabled_in_test_suite`<br>`test_plugins_security.py::test_core_does_not_import_network_modules` | — |
| SRS-NFR-SEC-06 | — | CI: Dockerfile `USER 10001`; крок `docker run … id -u` ≠ 0 (ci.yml); Trivy image (security.yml) |
| SRS-NFR-SEC-07 | — | CI: `cyclonedx-py environment` формує sbom.cdx.json (артефакт конвеєра) |
| SRS-NFR-REL-01 | `test_repository.py::test_integrity_after_sigkill_during_writes` | — |
| SRS-NFR-REL-02 | `test_engine.py::test_worker_crash_fails_run_within_five_seconds` | — |
| SRS-NFR-ROB-01 | `test_rpc.py::test_fuzz_no_unhandled_exceptions` | — |
| SRS-NFR-DATA-01 | `test_repository.py::test_migration_v1_to_v2_preserves_fixture` | — |
| SRS-NFR-QUAL-01 | — | CI: `pytest --cov --cov-fail-under=80` загалом і `coverage report --include=src/mcunc/domain/* --fail-under=85` (ядро, статистика) |
| SRS-NFR-QUAL-02 | — | CI: `radon cc` — жодної функції з CC > 10 (src, tools); `ruff check` (C901 ≤ 10); `mypy --strict` для всього пакета, крім згенерованого коду protobuf |
| SRS-NFR-QUAL-03 | — | CI: job `sonarcloud` (security.yml, SonarQube Cloud, `sonar.qualitygate.wait=true`) — виконується після додавання секрету SONAR_TOKEN; до того — ruff, mypy, radon, bandit, import-linter |
| SRS-NFR-QUAL-04 | — | CI: цей скрипт `tools/check_traceability.py` |
| SRS-NFR-EXT-01 | `test_plugins_security.py::test_example_plugin_model_runs_in_worker_processes` | — |
| SRS-NFR-PORT-01 | `test_cli_reports.py::test_cli_output_is_utf8_with_legacy_pipe_encoding` | CI matrix: ubuntu-24.04 і windows-2025 (`ci.yml`, job tests) |
| SRS-NFR-DEPL-01 | — | CI: `timeout-minutes: 10` для job tests; повні бенчмарки — у nightly.yml |
| SRS-NFR-OBS-01 | `test_cli_reports.py::test_json_lines_log_fields` | — |
