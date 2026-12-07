package main

import (
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"
)

func TestSecurityUpstreamInvalidation(t *testing.T) {

	statuses := []struct {
		code        int
		invalidated bool
	}{
		{200, false},
		{401, true},
		{403, false},
		{409, false},
		{500, false},
		{502, false},
		{503, false},
	}

	for _, tc := range statuses {

		store := newSessionStore()

		token, err := store.create("Basic test")

		if err != nil {
			t.Fatal(err)
		}

		req := httptest.NewRequest(
			"POST", "/transmission/rpc", nil,
		)

		req = withSessionInvalidator(
			req,
			func() {
				store.remove(token)
			},
		)

		resp := &http.Response{
			StatusCode: tc.code,
			Request:    req,
			Header:     make(http.Header),
		}

		resp.Header.Set(
			"WWW-Authenticate",
			`Basic realm="Transmission"`,
		)

		resp.Header.Set(
			"X-Transmission-Session-Id",
			"example-session-id",
		)

		handleUpstreamAuthentication(resp)

		_, valid := store.get(token)

		if valid == tc.invalidated {

			t.Errorf(
				"status %d: session invalidation mismatch",
				tc.code,
			)
		}

		if resp.Header.Get("WWW-Authenticate") != "" {
			t.Error("Backend challenge leaked")
		}

		if resp.Header.Get(
			"X-Transmission-Session-Id",
		) != "example-session-id" {

			t.Error("Transmission session handshake modified")
		}

		store.clear()
	}
}

func TestSecurityUnauthenticatedProxyUnchanged(
	t *testing.T,
) {

	resp := &http.Response{
		StatusCode: 401,
		Request:    httptest.NewRequest("GET", "/", nil),
		Header:     make(http.Header),
	}

	resp.Header.Set(
		"WWW-Authenticate",
		`Basic realm="Transmission"`,
	)

	handleUpstreamAuthentication(resp)

	if resp.Header.Get("WWW-Authenticate") == "" {
		t.Fatal("Non-session proxy challenge incorrectly removed")
	}
}

func TestSecurityDuplicateCookies(t *testing.T) {

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: "https://example.test",
	}

	tokenA, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	tokenB, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	name := sessionCookieName(cfg)

	cases := []struct {
		name     string
		first    string
		second   string
		expected string
	}{
		{
			name:     "identical duplicates",
			first:    tokenA,
			second:   tokenA,
			expected: tokenA,
		},
		{
			name:     "conflicting duplicates",
			first:    tokenA,
			second:   tokenB,
			expected: "",
		},
		{
			name:     "invalid identical duplicates",
			first:    "invalid-token",
			second:   "invalid-token",
			expected: "",
		},
	}

	for _, tc := range cases {

		t.Run(tc.name, func(t *testing.T) {

			for _, combined := range []bool{false, true} {

				r := httptest.NewRequest(
					"GET",
					"https://example.test/app/test/",
					nil,
				)

				if combined {

					r.Header.Set(
						"Cookie",
						name+"="+tc.first+"; "+
							name+"="+tc.second,
					)

				} else {

					r.Header.Add(
						"Cookie",
						name+"="+tc.first,
					)

					r.Header.Add(
						"Cookie",
						name+"="+tc.second,
					)
				}

				if got := readSessionToken(r, cfg); got != tc.expected {

					t.Fatalf(
						"Unexpected session cookie result: %s",
						tc.name,
					)
				}
			}
		})
	}
}

func TestSecurityTokenFormat(t *testing.T) {

	token, err := randomToken()

	if err != nil {
		t.Fatal(err)
	}

	if !validSessionToken(token) {
		t.Fatal("Valid random token rejected")
	}

	for _, invalid := range []string{
		"",
		"invalid",
		token + "=",
		token[:42] + "!",
	} {

		if validSessionToken(invalid) {
			t.Fatal("Invalid token accepted")
		}
	}
}

func TestSecurityChallengeTimerCleanup(t *testing.T) {

	store := newChallengeStore()

	defer store.clear()

	token, ok := store.create(
		"https://nas.example.test",
	)

	if !ok {
		t.Fatal("Challenge creation failed")
	}

	store.mu.Lock()

	item := store.items[token]

	item.Expires = time.Now().Add(
		-time.Second,
	)

	store.items[token] = item

	store.timers[token].Stop()

	store.timers[token] = time.AfterFunc(
		20*time.Millisecond,
		func() {
			store.expire(token)
		},
	)

	store.mu.Unlock()

	deadline := time.Now().Add(2 * time.Second)

	for time.Now().Before(deadline) {

		store.mu.Lock()

		empty := len(store.items) == 0 &&
			len(store.timers) == 0

		store.mu.Unlock()

		if empty {
			return
		}

		time.Sleep(10 * time.Millisecond)
	}

	t.Fatal("Expired challenge remains stored")
}

func TestSecurityChallengeConsumptionCancelsTimer(
	t *testing.T,
) {

	store := newChallengeStore()

	defer store.clear()

	origin := "https://nas.example.test"

	token, ok := store.create(origin)

	if !ok || !store.consume(token, origin) {
		t.Fatal("Challenge consumption failed")
	}

	store.mu.Lock()

	defer store.mu.Unlock()

	if len(store.items) != 0 ||
		len(store.timers) != 0 {

		t.Fatal("Consumed challenge resources remain")
	}
}

func TestSecurityConcurrentInvalidation(t *testing.T) {

	store := newSessionStore()

	defer store.clear()

	token, err := store.create("Basic test")

	if err != nil {
		t.Fatal(err)
	}

	var wg sync.WaitGroup

	for i := 0; i < 32; i++ {

		wg.Add(1)

		go func() {

			defer wg.Done()

			req := withSessionInvalidator(
				httptest.NewRequest("POST", "/", nil),
				func() {
					store.remove(token)
				},
			)

			handleUpstreamAuthentication(
				&http.Response{
					StatusCode: 401,
					Request:    req,
					Header:     make(http.Header),
				},
			)
		}()
	}

	wg.Wait()

	if store.count() != 0 {
		t.Fatal("Invalidated session remains stored")
	}
}
