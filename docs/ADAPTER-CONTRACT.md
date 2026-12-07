# Application adapter contract

Every application must provide:

## Identity

- Package identifier.
- Trusted package account and dedicated group.
- Application and data directory identity.
- Native fnOS ACL acceptance evidence.

## Service

- Executable and argument list.
- Startup health check.
- Graceful stop behavior.
- PID and executable identity verification.

## Configuration

- Configuration file inventory.
- Schema and field validation.
- Atomic writing implementation.
- Backup and restore validation.
- Application-specific migration logic.

## Gateway

- Upstream HTTP protocol.
- Authentication adapter.
- Cookie and session behavior.
- Trusted origin handling.
- Health and readiness checks.

## Build

- Pinned upstream version and SHA256.
- Architecture-specific build steps.
- Runtime library dependencies.
- Runtime licenses.
- ELF architecture verification.

## Upgrade

Incoming upgrade scripts must not assume that new runtime
modules have already replaced the installed old runtime.

Legacy compatibility must be tested explicitly.

## Recovery

Automatic recovery and automatic terminal cleanup remain
disabled by default.

The generic framework must not weaken private configuration,
lock-file or transaction-record permissions.

A native group-write permission exception must not be enabled
until application identity and effective ACL access are validated.
