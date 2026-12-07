# fnOS FPK Gateway

Reusable HTTP gateway for native fnOS FPK applications.

## Features

- Unix domain socket transport
- AMD64 and ARM64 static binaries
- HTTP reverse proxy
- Application adapter interface
- Transmission Basic Auth session adapter
- Multi-origin allowlist
- CSRF login challenge
- Browser origin initialization
- Configurable diagnostic logging

## Security

- HTTPS is the default recommendation.
- HTTP authentication requires explicit opt-in.
- Never disable upstream application authentication
  merely to enable mobile access.
- Browser origin and forwarded headers are not
  independent proof of TLS or user identity.
- Cookie paths do not provide complete isolation
  between applications sharing an origin.
- Generic adapter mode does not implement independent
  application authentication.
- Do not proxy untrusted web applications into the
  shared fnOS origin without a security review.

## Build

    ./scripts/build.sh all

## Test

    go vet ./...
    go test -race -count=1 ./...

## Debug

Diagnostic logging is disabled by default.

Enable it explicitly using:

    fnos-fpk-gateway --debug ...

## Configuration

The schemas and examples directories define the
planned standard configuration format.

The existing Transmission gateway-config.py remains
the runtime configuration reader until migration
is implemented.

Do not replace an existing gateway.json with the
new example format yet.

## Development status

Gateway 0.5.0
Template 1.0.0

Production release requires full authentication,
browser, lifecycle, multi-architecture and
native fnOS regression testing.
