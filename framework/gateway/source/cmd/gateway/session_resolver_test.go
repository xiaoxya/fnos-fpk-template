package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestActiveSessionResolver(t *testing.T) {

	const origin = "https://nas.example.test"

	cfg := Config{
		Prefix:       "/app/transmission-ee",
		PublicOrigin: origin,
	}

	cases := []struct {
		name       string
		mode       string
		wantActive bool
	}{
		{"single active", "single", true},
		{"identical active duplicates", "identical", true},
		{"stale then active", "stale-first", true},
		{"active then stale", "stale-last", true},
		{"two distinct active sessions", "conflict", false},
		{"only stale session", "stale-only", false},
		{"only invalid session", "invalid", false},
		{"missing cookie", "missing", false},
		{"foreign origin", "foreign", false},
		{"too many cookies", "overflow", false},
	}

	for _, tc := range cases {

		t.Run(tc.name, func(t *testing.T) {

			store := newSessionStore()

			defer store.clear()

			active, err := store.createForOrigin(
				"Basic dGVzdDp0ZXN0",
				origin,
			)

			if err != nil {
				t.Fatal(err)
			}

			second, err := store.createForOrigin(
				"Basic dGVzdDp0ZXN0",
				origin,
			)

			if err != nil {
				t.Fatal(err)
			}

			stale, err := randomToken()

			if err != nil {
				t.Fatal(err)
			}

			foreign, err := store.createForOrigin(
				"Basic dGVzdDp0ZXN0",
				"https://other.example.test",
			)

			if err != nil {
				t.Fatal(err)
			}

			name := sessionCookieName(cfg)

			// Test both RPC requests and navigation.
			for _, withOrigin := range []bool{false, true} {

				method := http.MethodGet

				if withOrigin {
					method = http.MethodPost
				}

				r := httptest.NewRequest(
					method,
					origin+"/app/transmission-ee/",
					nil,
				)

				if withOrigin {
					r.Header.Set("Origin", origin)
				}

				add := func(value string) {
					r.Header.Add(
						"Cookie",
						name+"="+value,
					)
				}

				switch tc.mode {

				case "single":
					add(active)

				case "identical":
					add(active)
					add(active)

				case "stale-first":
					add(stale)
					add(active)

				case "stale-last":
					add(active)
					add(stale)

				case "conflict":
					add(active)
					add(second)

				case "stale-only":
					add(stale)

				case "invalid":
					add("invalid-token")

				case "missing":

				case "foreign":
					add(foreign)

				case "overflow":
					for i := 0; i < 17; i++ {
						add(active)
					}
				}

				got := resolveActiveSessionToken(
					r, cfg, store,
				)

				want := ""

				if tc.wantActive {
					want = active
				}

				if got != want {

					t.Fatalf(
						"Unexpected session resolution: mode=%s withOrigin=%t",
						tc.mode,
						withOrigin,
					)
				}
			}
		})
	}
}

func TestActiveSessionResolverRevokedSession(t *testing.T) {

	const origin = "https://nas.example.test"

	cfg := Config{
		Prefix:       "/app/transmission-ee",
		PublicOrigin: origin,
	}

	store := newSessionStore()
	defer store.clear()

	revoked, err := store.createForOrigin(
		"Basic dGVzdDp0ZXN0",
		origin,
	)

	if err != nil {
		t.Fatal(err)
	}

	current, err := store.createForOrigin(
		"Basic dGVzdDp0ZXN0",
		origin,
	)

	if err != nil {
		t.Fatal(err)
	}

	store.remove(revoked)

	r := httptest.NewRequest(
		http.MethodGet,
		origin+"/app/transmission-ee/",
		nil,
	)

	name := sessionCookieName(cfg)

	r.Header.Add(
		"Cookie",
		name+"="+revoked,
	)

	r.Header.Add(
		"Cookie",
		name+"="+current,
	)

	if resolveActiveSessionToken(
		r, cfg, store,
	) != current {

		t.Fatal(
			"Revoked session blocked the current session",
		)
	}
}

func TestActiveSessionResolverCrossOrigin(t *testing.T) {

	const origin = "https://nas.example.test"

	cfg := Config{
		Prefix:       "/app/transmission-ee",
		PublicOrigin: origin,
	}

	store := newSessionStore()
	defer store.clear()

	token, err := store.createForOrigin(
		"Basic dGVzdDp0ZXN0",
		origin,
	)

	if err != nil {
		t.Fatal(err)
	}

	r := httptest.NewRequest(
		http.MethodPost,
		origin+"/app/transmission-ee/transmission/rpc",
		nil,
	)

	r.Header.Set(
		"Origin",
		"https://other.example.test",
	)

	r.AddCookie(&http.Cookie{
		Name:  sessionCookieName(cfg),
		Value: token,
	})

	if resolveActiveSessionToken(
		r, cfg, store,
	) != "" {

		t.Fatal("Cross-origin session accepted")
	}
}
