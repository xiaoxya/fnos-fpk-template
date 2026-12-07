package main

import (
	"crypto/sha256"
	"encoding/base64"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestAccountPageAuthenticated(t *testing.T) {

	cfg := Config{
		Prefix: "/app/transmission-ee",
		Title:  "Transmission EE",
		Entry:  "/transmission/web/",
	}

	rec := httptest.NewRecorder()

	renderAccountPage(rec, cfg, true)

	body := rec.Body.String()

	for _, expected := range []string{
		"应用会话管理",
		"Transmission EE",
		"已登录",
		"退出应用登录",
		"/app/transmission-ee/transmission/web/",
	} {

		if !strings.Contains(body, expected) {

			t.Errorf(
				"Missing page content: %s",
				expected,
			)
		}
	}

	if rec.Header().Get("Cache-Control") != "no-store" {
		t.Fatal("Account page is cacheable")
	}

	csp := rec.Header().Get(
		"Content-Security-Policy",
	)

	if !strings.Contains(csp, "connect-src 'self'") {
		t.Fatal("Missing same-origin fetch policy")
	}

	if strings.Contains(csp, "script-src 'unsafe-inline'") {
		t.Fatal("Unsafe script policy")
	}

	// Verify that the rendered JavaScript matches
	// the exact CSP hash allowed by the response.

	start := strings.Index(body, "<script>")
	end := strings.Index(body, "</script>")

	if start < 0 || end <= start {
		t.Fatal("Account script missing")
	}

	script := body[start+len("<script>") : end]

	hash := sha256.Sum256(
		[]byte(script),
	)

	expectedHash := base64.StdEncoding.EncodeToString(
		hash[:],
	)

	if !strings.Contains(
		csp,
		"'sha256-"+expectedHash+"'",
	) {

		t.Fatal("Rendered script CSP hash mismatch")
	}
}

func TestAccountPageUnauthenticated(t *testing.T) {

	cfg := Config{
		Prefix: "/app/transmission-ee",
		Title:  "Transmission EE",
		Entry:  "/transmission/web/",
	}

	rec := httptest.NewRecorder()

	renderAccountPage(rec, cfg, false)

	body := rec.Body.String()

	if !strings.Contains(body, "尚未登录") {
		t.Fatal("Missing unauthenticated state")
	}

	if strings.Contains(body, `id="logout"`) {
		t.Fatal("Logout button exposed without session")
	}

	if !strings.Contains(
		body,
		"/app/transmission-ee/_auth/login",
	) {

		t.Fatal("Login navigation missing")
	}
}

func TestAccountPageEscaping(t *testing.T) {

	cfg := Config{
		Prefix: "/app/gateway-test",
		Title:  `<script>alert(1)</script>`,
		Entry:  "/",
	}

	rec := httptest.NewRecorder()

	renderAccountPage(rec, cfg, true)

	if strings.Contains(
		rec.Body.String(),
		`<script>alert(1)</script>`,
	) {

		t.Fatal("Unsafe title rendering")
	}
}

func TestAccountRouteIsolation(t *testing.T) {

	cfg := Config{
		Mode:         "proxy",
		Adapter:      "transmission",
		AuthMode:     "basic-session",
		Prefix:       "/app/transmission-ee",
		Title:        "Transmission EE",
		Entry:        "/transmission/web/",
		PublicOrigin: "https://nas.example.test",
	}

	upstreamCalled := false

	upstream := http.HandlerFunc(
		func(w http.ResponseWriter, r *http.Request) {
			upstreamCalled = true
			w.WriteHeader(200)
		},
	)

	handler, err := newAuthenticatedHandler(
		cfg,
		upstream,
	)

	if err != nil {
		t.Fatal(err)
	}

	path := cfg.Prefix + "/_auth/account"

	for _, tc := range []struct {
		method string
		status int
	}{
		{"GET", 200},
		{"POST", 405},
		{"DELETE", 405},
	} {

		req := httptest.NewRequest(
			tc.method,
			path,
			nil,
		)

		rec := httptest.NewRecorder()

		handler.ServeHTTP(rec, req)

		if rec.Code != tc.status {

			t.Errorf(
				"%s: expected %d, got %d",
				tc.method,
				tc.status,
				rec.Code,
			)
		}
	}

	if upstreamCalled {
		t.Fatal("Account route reached upstream")
	}
}
