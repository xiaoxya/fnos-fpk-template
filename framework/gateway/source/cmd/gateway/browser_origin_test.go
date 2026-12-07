package main

import (
	"net/http/httptest"
	"testing"
)

func TestBrowserOriginHTTPSMismatch(t *testing.T) {

	cfg := Config{
		AllowHTTP: true,
		PublicOrigin: "http://192.168.100.9:5666," +
			"https://192.168.100.9:5667," +
			"https://fn.negg.cc:4443",
	}

	req := httptest.NewRequest(
		"POST", "/", nil,
	)

	req.Host = "192.168.100.9"

	req.Header.Set("Origin", "null")

	// Reproduce actual fnOS behaviour.
	req.Header.Set(
		"X-Forwarded-Proto",
		"http",
	)

	selected := validateBrowserOrigin(
		req,
		cfg,
		"https://192.168.100.9:5667",
	)

	if selected != "https://192.168.100.9:5667" {
		t.Fatal("HTTPS origin incorrectly resolved")
	}

	cookie := makeSessionCookie(
		originCookieConfig(cfg, selected),
		"test",
		3600,
	)

	if !cookie.Secure {
		t.Fatal("HTTPS session cookie is not Secure")
	}

	if validateBrowserOrigin(
		req,
		cfg,
		"https://invalid.example",
	) != "" {
		t.Fatal("Unknown origin accepted")
	}

	req.Header.Set(
		"Origin",
		"http://192.168.100.9:5666",
	)

	if validateBrowserOrigin(
		req,
		cfg,
		selected,
	) != "" {
		t.Fatal("Conflicting Origin accepted")
	}

	req.Header.Set("Origin", "null")

	req.Header.Set(
		"Sec-Fetch-Site",
		"cross-site",
	)

	if validateBrowserOrigin(
		req,
		cfg,
		selected,
	) != "" {
		t.Fatal("Cross-site request accepted")
	}
}

func TestBrowserOriginCustomDomain(t *testing.T) {

	cfg := Config{
		PublicOrigin: "https://fn.negg.cc:4443",
	}

	req := httptest.NewRequest(
		"POST", "/", nil,
	)

	req.Host = "fn.negg.cc"

	req.Header.Set("Origin", "null")

	req.Header.Set(
		"X-Forwarded-Host",
		"fn.negg.cc:4443",
	)

	if validateBrowserOrigin(
		req,
		cfg,
		"https://fn.negg.cc:4443",
	) == "" {
		t.Fatal("Custom HTTPS domain rejected")
	}
}
