package main

import (
	"net/http"
	"net/http/httptest"
	"net/url"
	"testing"
	"time"
)

func TestCSRFCookieCompatibility(t *testing.T) {

	const origin = "https://example.test"

	cfg := Config{
		Prefix:       "/app/test",
		PublicOrigin: origin,
	}

	cases := []struct {
		name     string
		mode     string
		expected bool
	}{
		{"single valid cookie", "single", true},
		{"identical duplicate cookies", "identical", true},
		{"conflicting duplicate cookies", "conflict", false},
		{"missing cookie", "missing", false},
		{"form token mismatch", "mismatch", false},
		{"expired challenge", "expired", false},
		{"origin mismatch", "origin", false},
	}

	for _, tc := range cases {

		t.Run(tc.name, func(t *testing.T) {

			store := newChallengeStore()

			defer store.clear()

			token, ok := store.create(origin)

			if !ok {
				t.Fatal("cannot create challenge")
			}

			other, err := randomToken()

			if err != nil {
				t.Fatal(err)
			}

			selectedOrigin := origin

			r := httptest.NewRequest(
				http.MethodPost,
				origin+"/app/test/_auth/login",
				nil,
			)

			r.PostForm = url.Values{
				"csrf_token": {token},
			}

			name := isolatedChallengeCookieName(
				originCookieConfig(cfg, origin),
				token,
			)

			switch tc.mode {

			case "single":

				r.Header.Add(
					"Cookie", name+"="+token,
				)

			case "identical":

				r.Header.Add(
					"Cookie",
					name+"="+token+"; "+name+"="+token,
				)

			case "conflict":

				r.Header.Add(
					"Cookie",
					name+"="+token+"; "+name+"="+other,
				)

			case "missing":

				// No cookie supplied.

			case "mismatch":

				r.Header.Add(
					"Cookie", name+"="+other,
				)

			case "expired":

				store.mu.Lock()

				item := store.items[token]
				item.Expires = time.Now().Add(-time.Second)
				store.items[token] = item

				store.mu.Unlock()

				r.Header.Add(
					"Cookie", name+"="+token,
				)

			case "origin":

				selectedOrigin = "https://other.example.test"

				r.Header.Add(
					"Cookie", name+"="+token,
				)
			}

			got := verifyLoginChallenge(
				r,
				cfg,
				store,
				selectedOrigin,
			)

			if got != tc.expected {

				t.Fatalf(
					"Unexpected CSRF verification result: %t",
					got,
				)
			}

			// A successfully consumed challenge must
			// never be accepted a second time.

			if got {

				if verifyLoginChallenge(
					r,
					cfg,
					store,
					selectedOrigin,
				) {

					t.Fatal(
						"Consumed challenge accepted again",
					)
				}
			}
		})
	}
}
