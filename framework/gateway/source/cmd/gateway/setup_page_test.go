package main

import (
	"net/http/httptest"
	"strings"
	"testing"
)

func TestSetupMode(t *testing.T) {
	cfg := Config{
		Prefix:    "/app/transmission-ee",
		Title:     "Transmission EE",
		Mode:      "test",
		AuthMode:  "none",
		SetupPage: true,
	}

	handler, err := selectHandler(cfg)

	if err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		method   string
		path     string
		expected int
		content  string
	}{
		{"GET", cfg.Prefix, 200, "网关尚未配置"},
		{"GET", cfg.Prefix + "/", 200, "Setup Mode"},
		{"GET", cfg.Prefix + "/health", 200, `"mode":"setup"`},
		{"GET", "/", 404, ""},
		{"GET", cfg.Prefix + "/transmission/web/", 404, ""},
		{"GET", cfg.Prefix + "/_auth/login", 404, ""},
		{"POST", cfg.Prefix + "/_auth/login", 405, ""},
		{"POST", cfg.Prefix + "/transmission/rpc", 405, ""},
	}

	for _, tc := range cases {
		req := httptest.NewRequest(
			tc.method,
			tc.path,
			nil,
		)

		rec := httptest.NewRecorder()

		handler.ServeHTTP(rec, req)

		if rec.Code != tc.expected {
			t.Errorf(
				"%s %s: expected %d, got %d",
				tc.method,
				tc.path,
				tc.expected,
				rec.Code,
			)
		}

		if tc.content != "" &&
			!strings.Contains(
				rec.Body.String(),
				tc.content,
			) {

			t.Errorf(
				"Expected content missing: %s",
				tc.path,
			)
		}
	}
}

func TestSetupRejectsProxyMode(t *testing.T) {
	cfg := Config{
		Mode:      "proxy",
		AuthMode:  "none",
		SetupPage: true,
	}

	if _, err := selectHandler(cfg); err == nil {
		t.Fatal("Setup mode must not enable proxying")
	}
}
