package main

import (
	"net/http"
	"net/http/httptest"
	"net/url"
	"testing"
)

func TestIsolatedChallengeCookies(t *testing.T) {

	const origin = "https://example.test"

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: origin,
	}

	store := newChallengeStore()
	defer store.clear()

	tokenA, ok := store.create(origin)

	if !ok {
		t.Fatal("cannot create challenge A")
	}

	tokenB, ok := store.create(origin)

	if !ok {
		t.Fatal("cannot create challenge B")
	}

	cookieA := makeChallengeCookie(cfg, tokenA)
	cookieB := makeChallengeCookie(cfg, tokenB)

	if cookieA.Name == cookieB.Name {
		t.Fatal("challenge cookie names collided")
	}

	if !cookieA.HttpOnly ||
		!cookieA.Secure ||
		cookieA.SameSite != http.SameSiteStrictMode {

		t.Fatal("cookie security attributes changed")
	}

	request := func(token string) *http.Request {

		r := httptest.NewRequest(
			http.MethodPost,
			origin+"/app/test/_auth/login",
			nil,
		)

		r.PostForm = url.Values{
			"csrf_token": {token},
		}

		// Simulate multiple conflicting legacy cookies.
		r.Header.Add(
			"Cookie",
			challengeCookieName(cfg)+"="+tokenA,
		)

		r.Header.Add(
			"Cookie",
			challengeCookieName(cfg)+"="+tokenB,
		)

		// Both new independent challenges coexist.
		r.AddCookie(cookieA)
		r.AddCookie(cookieB)

		return r
	}

	if !verifyLoginChallenge(
		request(tokenA),
		cfg,
		store,
		origin,
	) {

		t.Fatal("challenge A rejected")
	}

	if !verifyLoginChallenge(
		request(tokenB),
		cfg,
		store,
		origin,
	) {

		t.Fatal("challenge B rejected")
	}

	if verifyLoginChallenge(
		request(tokenA),
		cfg,
		store,
		origin,
	) {

		t.Fatal("challenge A replay accepted")
	}
}

func TestIsolatedChallengeMissingCookie(t *testing.T) {

	const origin = "https://example.test"

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: origin,
	}

	store := newChallengeStore()
	defer store.clear()

	token, ok := store.create(origin)

	if !ok {
		t.Fatal("cannot create challenge")
	}

	r := httptest.NewRequest(
		http.MethodPost,
		origin+"/app/test/_auth/login",
		nil,
	)

	r.PostForm = url.Values{
		"csrf_token": {token},
	}

	// A matching legacy cookie must not substitute
	// for the actual challenge-specific cookie.
	r.Header.Add(
		"Cookie",
		challengeCookieName(cfg)+"="+token,
	)

	if verifyLoginChallenge(
		r, cfg, store, origin,
	) {

		t.Fatal("missing isolated cookie accepted")
	}
}

func TestIsolatedChallengeWrongCookie(t *testing.T) {

	const origin = "https://example.test"

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: origin,
	}

	store := newChallengeStore()
	defer store.clear()

	tokenA, ok := store.create(origin)

	if !ok {
		t.Fatal("cannot create challenge A")
	}

	tokenB, ok := store.create(origin)

	if !ok {
		t.Fatal("cannot create challenge B")
	}

	r := httptest.NewRequest(
		http.MethodPost,
		origin+"/app/test/_auth/login",
		nil,
	)

	r.PostForm = url.Values{
		"csrf_token": {tokenA},
	}

	r.AddCookie(
		makeChallengeCookie(cfg, tokenB),
	)

	if verifyLoginChallenge(
		r, cfg, store, origin,
	) {

		t.Fatal("wrong challenge cookie accepted")
	}
}

func TestIsolatedChallengeCookieCleanup(t *testing.T) {

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: "https://example.test",
	}

	token, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	original := makeChallengeCookie(cfg, token)
	expired := expireChallengeCookie(cfg, token)

	if expired.Name != original.Name ||
		expired.Path != original.Path ||
		expired.Secure != original.Secure ||
		expired.HttpOnly != original.HttpOnly ||
		expired.SameSite != original.SameSite {

		t.Fatal("cookie cleanup attributes mismatch")
	}

	if expired.MaxAge >= 0 || expired.Value != "" {
		t.Fatal("cookie not expired")
	}
}
