package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestGatewayPaths(t *testing.T) {
	cfg := Config{
		Socket: "/tmp/gateway-test.sock",
		Prefix: "/app/fnos-gateway-test",
		Title:  "FPK Gateway Test",
	}

	handler := newHandler(cfg)

	tests := []struct {
		Method string
		Path   string
		Code   int
	}{
		{"GET", "/", 404},
		{"GET", cfg.Prefix, 307},
		{"GET", cfg.Prefix + "/", 200},
		{"GET", cfg.Prefix + "/health", 200},
		{"GET", cfg.Prefix + "/unknown", 404},
		{"GET", cfg.Prefix + "-invalid/", 404},
		{"GET", "/api/test", 404},
		{"POST", cfg.Prefix + "/", 405},
		{"HEAD", cfg.Prefix + "/", 200},
	}

	for _, tc := range tests {

		req := httptest.NewRequest(
			tc.Method,
			tc.Path,
			nil,
		)

		rec := httptest.NewRecorder()

		handler.ServeHTTP(rec, req)

		if rec.Code != tc.Code {

			t.Errorf(
				"%s %s: expected %d, got %d",
				tc.Method,
				tc.Path,
				tc.Code,
				rec.Code,
			)
		}
	}
}

func TestGatewayPage(t *testing.T) {
	cfg := Config{
		Socket: "/tmp/gateway-test.sock",
		Prefix: "/app/fnos-gateway-test",
		Title:  "FPK Gateway Test",
	}

	req := httptest.NewRequest(
		http.MethodGet,
		cfg.Prefix+"/",
		nil,
	)

	rec := httptest.NewRecorder()

	newHandler(cfg).ServeHTTP(rec, req)

	if !strings.Contains(
		rec.Body.String(),
		"Gateway Connected",
	) {
		t.Fatal("gateway page missing expected text")
	}

	if rec.Header().Get(
		"X-Frame-Options",
	) != "SAMEORIGIN" {
		t.Fatal("missing frame protection")
	}
}

func TestInvalidConfig(t *testing.T) {

	for _, prefix := range []string{
		"",
		"/",
		"/other/test",
		"/app/test/../invalid",
		"/app/test/",
	} {

		cfg := Config{
			Socket: "/tmp/gateway.sock",
			Prefix: prefix,
			Title:  "Test",
		}

		if validateConfig(cfg) == nil {

			t.Errorf(
				"invalid prefix accepted: %s",
				prefix,
			)
		}
	}
}
