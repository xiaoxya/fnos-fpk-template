# Framework extraction inventory

Extracted source files require dependency review before production use.

| Module | Adaptation areas |
|---|---|
| `framework/backup/backup-manager.py` | filesystem, permissions, relative_dependencies |
| `framework/backup/restore-config` | configuration, filesystem |
| `framework/backup/restore-config-entry.py` | application_identity, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/gateway-config.py` | application_identity, rpc_protocol, configuration, gateway_adapter, filesystem, relative_dependencies |
| `framework/gateway/gateway-control` | application_identity, rpc_protocol, gateway_adapter, filesystem |
| `framework/gateway/gateway-diagnostic.py` |  |
| `framework/gateway/source/cmd/gateway/account_page.go` |  |
| `framework/gateway/source/cmd/gateway/account_page_test.go` | application_identity, rpc_protocol, gateway_adapter |
| `framework/gateway/source/cmd/gateway/adapter.go` |  |
| `framework/gateway/source/cmd/gateway/adapter_transmission.go` | rpc_protocol |
| `framework/gateway/source/cmd/gateway/adapter_transmission_test.go` | rpc_protocol, gateway_adapter |
| `framework/gateway/source/cmd/gateway/auth.go` | rpc_protocol, gateway_adapter |
| `framework/gateway/source/cmd/gateway/browser_origin.go` | application_identity |
| `framework/gateway/source/cmd/gateway/browser_origin_test.go` |  |
| `framework/gateway/source/cmd/gateway/cookie_compat_test.go` |  |
| `framework/gateway/source/cmd/gateway/csrf.go` |  |
| `framework/gateway/source/cmd/gateway/csrf_cookie_compat_test.go` |  |
| `framework/gateway/source/cmd/gateway/csrf_isolation_test.go` |  |
| `framework/gateway/source/cmd/gateway/csrf_test.go` |  |
| `framework/gateway/source/cmd/gateway/logging.go` |  |
| `framework/gateway/source/cmd/gateway/login_page.go` |  |
| `framework/gateway/source/cmd/gateway/main.go` | gateway_adapter |
| `framework/gateway/source/cmd/gateway/main_test.go` |  |
| `framework/gateway/source/cmd/gateway/origin_test.go` | application_identity |
| `framework/gateway/source/cmd/gateway/proxy.go` | rpc_protocol, gateway_adapter |
| `framework/gateway/source/cmd/gateway/proxy_test.go` | rpc_protocol |
| `framework/gateway/source/cmd/gateway/rotating_log.go` |  |
| `framework/gateway/source/cmd/gateway/rotating_log_test.go` |  |
| `framework/gateway/source/cmd/gateway/security.go` |  |
| `framework/gateway/source/cmd/gateway/security_proxy_test.go` | application_identity, rpc_protocol, gateway_adapter |
| `framework/gateway/source/cmd/gateway/security_test.go` | rpc_protocol |
| `framework/gateway/source/cmd/gateway/session.go` |  |
| `framework/gateway/source/cmd/gateway/session_cleanup_test.go` |  |
| `framework/gateway/source/cmd/gateway/session_resolver.go` |  |
| `framework/gateway/source/cmd/gateway/session_resolver_test.go` | application_identity, rpc_protocol |
| `framework/gateway/source/cmd/gateway/session_test.go` |  |
| `framework/gateway/source/cmd/gateway/setup_page.go` |  |
| `framework/gateway/source/cmd/gateway/setup_page_test.go` | application_identity, rpc_protocol |
| `framework/gateway/source/examples/demo/app/bin/demo-config.py` | configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/scripts/build.sh` |  |
| `framework/gateway/source/scripts/config-compat.py` | relative_dependencies |
| `framework/gateway/source/scripts/config-schema-v2.py` | relative_dependencies |
| `framework/gateway/source/scripts/config-schema.py` | application_identity, rpc_protocol, gateway_adapter |
| `framework/gateway/source/scripts/demo-icons.py` |  |
| `framework/gateway/source/scripts/gateway-control.py` | configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/scripts/gateway-runtime.py` | gateway_adapter, filesystem, relative_dependencies |
| `framework/gateway/source/scripts/gateway-settings-v2.py` | relative_dependencies |
| `framework/gateway/source/scripts/generate-wizard-v2.py` | application_identity, relative_dependencies |
| `framework/gateway/source/scripts/generate-wizard-v3.py` | application_identity, relative_dependencies |
| `framework/gateway/source/scripts/integrate.py` | rpc_protocol, configuration, gateway_adapter, relative_dependencies |
| `framework/gateway/source/scripts/native-integration.py` | application_identity, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/scripts/package-demo.sh` | application_identity, configuration, relative_dependencies |
| `framework/gateway/source/scripts/package-integration.py` | relative_dependencies |
| `framework/gateway/source/scripts/package-test.sh` | filesystem |
| `framework/gateway/source/scripts/test-transmission-session.py` | application_identity, core_program, rpc_protocol, configuration, gateway_adapter, permissions |
| `framework/gateway/source/scripts/test-transmission.py` | application_identity, core_program, rpc_protocol, configuration, gateway_adapter, permissions |
| `framework/gateway/source/templates/network-discovery.py` |  |
| `framework/gateway/source/tests/test-config-authorization.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-config-authorized-transaction.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-config-compat.py` | configuration, relative_dependencies |
| `framework/gateway/source/tests/test-config-confirmation.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-config-console.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-config-planner.py` | application_identity, rpc_protocol, configuration, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-config-schema-v2.py` | relative_dependencies |
| `framework/gateway/source/tests/test-config-schema.py` | application_identity, rpc_protocol, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-config-transaction-v2.py` | application_identity, filesystem |
| `framework/gateway/source/tests/test-config-transaction.py` | application_identity, rpc_protocol, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-config-worker.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-config-writer-lock.py` | application_identity, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-console-tty.py` | application_identity |
| `framework/gateway/source/tests/test-controller-pipeline.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-core-frozen-writer.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-core-incremental.py` | application_identity, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-core-patch.py` | application_identity, rpc_protocol, relative_dependencies |
| `framework/gateway/source/tests/test-core-plan.py` | application_identity, rpc_protocol, configuration, filesystem |
| `framework/gateway/source/tests/test-core-port-probe.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-crash-consistency.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-demo.py` | relative_dependencies |
| `framework/gateway/source/tests/test-fnos-root-permissions.py` | application_identity, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-frozen-transaction.py` | application_identity, rpc_protocol, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-gateway-control.py` | relative_dependencies |
| `framework/gateway/source/tests/test-gateway-independent.py` | application_identity, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-gateway-runtime.py` | application_identity, rpc_protocol, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-gateway-settings-v2.py` | configuration, relative_dependencies |
| `framework/gateway/source/tests/test-gateway-settings.py` | application_identity, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-generic-schema-runtime.py` | configuration, relative_dependencies |
| `framework/gateway/source/tests/test-integrator.py` | application_identity, rpc_protocol, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-journal-integration.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-lifecycle-control.py` | application_identity, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-lifecycle-recovery-gate.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-mutation-process.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-native-environment.py` | application_identity, filesystem |
| `framework/gateway/source/tests/test-native-integration.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-native-lock-inheritance.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-native-upgrade-compat.py` | application_identity, rpc_protocol, configuration, filesystem, permissions |
| `framework/gateway/source/tests/test-network-discovery.py` | relative_dependencies |
| `framework/gateway/source/tests/test-package-integration.py` | relative_dependencies |
| `framework/gateway/source/tests/test-recovery-executor.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-recovery-maintenance.py` | application_identity, rpc_protocol, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-recovery-safety.py` | application_identity, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-restore-config-entry.py` | application_identity, rpc_protocol, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-rpc-timewait-regression.py` | application_identity |
| `framework/gateway/source/tests/test-service-control-entry.py` | application_identity, core_program, rpc_protocol, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-service-launch.py` | application_identity, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-service-pipeline.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-setup-debug.py` | application_identity, rpc_protocol, configuration, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-structured-authorization.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-transaction-journal.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-transaction-lock-inheritance.py` | application_identity, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-transaction-recovery.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-transmission-schema-runtime.py` | application_identity, rpc_protocol, configuration, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-unified-cleanup.py` | application_identity, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-unified-rollback.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-unified-schema-v2.py` | application_identity, rpc_protocol, configuration, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-v2-lock-inheritance.py` | application_identity, filesystem, permissions, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-input-v3.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-input.py` | application_identity, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-integration.py` | application_identity, configuration, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-planner-v2.py` | application_identity, rpc_protocol, configuration, filesystem, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-v2.py` | application_identity, relative_dependencies |
| `framework/gateway/source/tests/test-wizard-v3.py` | relative_dependencies |
| `framework/gateway/source/tests/test-worker-fd.py` | application_identity, relative_dependencies |
| `framework/lifecycle/lifecycle-control.py` | application_identity, configuration, filesystem, permissions, relative_dependencies |
| `framework/lifecycle/service-control-entry.py` | filesystem, relative_dependencies |
| `framework/logging/log-writer.py` |  |
| `framework/security/config-writer-lock.py` | relative_dependencies |
| `framework/security/mutation-process.py` | application_identity, filesystem, permissions |
| `framework/service/service-launch.py` | permissions, relative_dependencies |
| `framework/service/service-pipeline.py` | core_program, filesystem, relative_dependencies |
| `framework/transaction/config-authorized-transaction.py` | filesystem, permissions, relative_dependencies |
| `framework/transaction/config-confirmation.py` | configuration, permissions |
| `framework/transaction/recovery-executor.py` | configuration, permissions, relative_dependencies |
| `framework/transaction/recovery-maintenance.py` | application_identity, filesystem, relative_dependencies |
| `framework/transaction/transaction-journal.py` | application_identity, configuration, filesystem, permissions, relative_dependencies |
| `framework/transaction/transaction-recovery.py` | configuration, filesystem, permissions, relative_dependencies |
| `builder/architecture.sh` | application_identity |
| `builder/build-isolated-multiarch.sh` | application_identity, gateway_adapter, relative_dependencies |
| `builder/multiarch-build.sh` | application_identity |
| `builder/normalize-fpk.py` |  |
| `builder/package-original.sh` | application_identity, core_program |
| `builder/release.sh` | application_identity, gateway_adapter |
| `builder/validate-elf.py` |  |
| `builder/verify-fpk.sh` | core_program |
