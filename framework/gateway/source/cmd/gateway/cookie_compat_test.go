package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestCookieCompatIdenticalDuplicates(t *testing.T) {

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/",
		nil,
	)

	r.Header.Add("Cookie", "test_cookie=abc")
	r.Header.Add("Cookie", "test_cookie=abc")

	c, ok := uniqueCookie(r, "test_cookie")

	if !ok || c.Value != "abc" {
		t.Fatal("identical duplicates rejected")
	}
}

func TestCookieCompatConflictingDuplicates(t *testing.T) {

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/",
		nil,
	)

	r.Header.Add("Cookie", "test_cookie=abc")
	r.Header.Add("Cookie", "test_cookie=def")

	if _, ok := uniqueCookie(r, "test_cookie"); ok {
		t.Fatal("conflicting duplicates accepted")
	}
}

func TestCookieCompatMissingCookie(t *testing.T) {

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/",
		nil,
	)

	if _, ok := uniqueCookie(r, "test_cookie"); ok {
		t.Fatal("missing cookie accepted")
	}
}

func TestCookieCompatSingleCookie(t *testing.T) {

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/",
		nil,
	)

	r.Header.Set("Cookie", "test_cookie=abc")

	c, ok := uniqueCookie(r, "test_cookie")

	if !ok || c.Value != "abc" {
		t.Fatal("valid single cookie rejected")
	}
}

func TestCookieCompatDuplicateSession(t *testing.T) {

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: "https://example.test",
	}

	token, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/app/test/",
		nil,
	)

	name := sessionCookieName(cfg)

	r.Header.Add("Cookie", name+"="+token)
	r.Header.Add("Cookie", name+"="+token)

	if readSessionToken(r, cfg) != token {
		t.Fatal("identical session cookies rejected")
	}
}

func TestCookieCompatConflictingSession(t *testing.T) {

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: "https://example.test",
	}

	a, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	b, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	r := httptest.NewRequest(
		http.MethodGet,
		"https://example.test/app/test/",
		nil,
	)

	name := sessionCookieName(cfg)

	r.Header.Add("Cookie", name+"="+a)
	r.Header.Add("Cookie", name+"="+b)

	if readSessionToken(r, cfg) != "" {
		t.Fatal("conflicting sessions accepted")
	}
}
