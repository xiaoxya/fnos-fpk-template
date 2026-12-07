package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

const testHTTP = "http://192.168.100.9:5666"
const testHTTPS = "https://192.168.100.9:5667"

func TestMultipleOrigins(t *testing.T) {
	cfg := Config{
		Prefix:       "/app/transmission-ee",
		PublicOrigin: testHTTP + "," + testHTTPS,
		AllowHTTP:    true,
	}

	if err := validatePublicOrigins(cfg); err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		origin   string
		expected bool
	}{
		{testHTTP, true},
		{testHTTPS, true},
		{"http://192.168.100.9:5667", false},
		{"https://192.168.100.9:5666", false},
		{"http://192.168.100.9:9999", false},
		{"https://example.com", false},
		{"null", false},
		{"", false},
		{testHTTPS + ".evil.example", false},
	}

	for _, tc := range cases {
		req := httptest.NewRequest(
			http.MethodPost, "/", nil,
		)

		if tc.origin != "" {
			req.Header.Set("Origin", tc.origin)
		}

		if validOrigin(req, cfg) != tc.expected {
			t.Errorf("unexpected result: %q", tc.origin)
		}
	}
}

func TestOriginCookieIsolation(t *testing.T) {
	cfg := Config{
		Prefix:       "/app/transmission-ee",
		PublicOrigin: testHTTP + "," + testHTTPS,
		AllowHTTP:    true,
	}

	secureCookie := makeSessionCookie(
		originCookieConfig(cfg, testHTTPS),
		"test", 3600,
	)

	httpCookie := makeSessionCookie(
		originCookieConfig(cfg, testHTTP),
		"test", 3600,
	)

	if !secureCookie.Secure {
		t.Fatal("HTTPS cookie must be Secure")
	}

	if httpCookie.Secure {
		t.Fatal("HTTP compatibility cookie cannot be Secure")
	}

	if secureCookie.Name == httpCookie.Name {
		t.Fatal("HTTP and HTTPS cookie names must differ")
	}

	if !secureCookie.HttpOnly || !httpCookie.HttpOnly {
		t.Fatal("HttpOnly required")
	}

	if secureCookie.SameSite != http.SameSiteStrictMode ||
		httpCookie.SameSite != http.SameSiteStrictMode {
		t.Fatal("SameSite Strict required")
	}
}

func TestHTTPDisabledByDefault(t *testing.T) {
	cfg := Config{
		PublicOrigin: testHTTP + "," + testHTTPS,
		AllowHTTP:    false,
	}

	if validatePublicOrigins(cfg) == nil {
		t.Fatal("HTTP must require explicit enablement")
	}
}

func TestSessionOriginBinding(t *testing.T) {
	store := newSessionStore()

	token, err := store.createForOrigin(
		"Basic temporary-test",
		testHTTPS,
	)

	if err != nil {
		t.Fatal(err)
	}

	session, ok := store.get(token)

	if !ok || session.Origin != testHTTPS {
		t.Fatal("session origin not preserved")
	}
}

func TestCrossSiteOriginRejected(t *testing.T) {
	cfg := Config{
		PublicOrigin: testHTTPS,
	}

	req := httptest.NewRequest(http.MethodPost, "/", nil)

	req.Header.Set("Origin", testHTTPS)
	req.Header.Set("Sec-Fetch-Site", "cross-site")

	if validOrigin(req, cfg) {
		t.Fatal("cross-site request accepted")
	}

	req.Header.Del("Sec-Fetch-Site")
	req.Header.Add("Origin", testHTTPS)

	if validOrigin(req, cfg) {
		t.Fatal("duplicate Origin accepted")
	}
}
