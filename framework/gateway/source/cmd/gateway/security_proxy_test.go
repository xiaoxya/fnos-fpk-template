package main

import (
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

func TestSecurityProxyContextPropagation(t *testing.T) {

	var status atomic.Int32

	status.Store(409)

	backend := httptest.NewServer(
		http.HandlerFunc(
			func(w http.ResponseWriter, r *http.Request) {

				w.Header().Set(
					"WWW-Authenticate",
					`Basic realm="Transmission"`,
				)

				w.Header().Set(
					"X-Transmission-Session-Id",
					"backend-handshake-id",
				)

				w.WriteHeader(int(status.Load()))
			},
		),
	)

	defer backend.Close()

	cfg := Config{
		Mode:         "proxy",
		Adapter:      "transmission",
		Prefix:       "/app/transmission-ee",
		Entry:        "/transmission/web/",
		Upstream:     backend.URL,
		AuthMode:     "basic-session",
		PublicOrigin: "https://nas.example.test",
	}

	handler, err := newProxyHandler(cfg)

	if err != nil {
		t.Fatal(err)
	}

	store := newSessionStore()

	defer store.clear()

	token, err := store.createForOrigin(
		"Basic dXNlcjpwYXNz",
		cfg.PublicOrigin,
	)

	if err != nil {
		t.Fatal(err)
	}

	execute := func() *httptest.ResponseRecorder {

		req := httptest.NewRequest(
			"POST",
			cfg.Prefix+"/transmission/rpc",
			nil,
		)

		req.Header.Set(
			transmissionAuthHeader,
			"Basic dXNlcjpwYXNz",
		)

		req = withSessionInvalidator(
			req,
			func() {
				store.remove(token)
			},
		)

		rec := httptest.NewRecorder()

		handler.ServeHTTP(rec, req)

		return rec
	}

	rec := execute()

	if rec.Code != 409 {
		t.Fatalf("Expected 409, got %d", rec.Code)
	}

	if rec.Header().Get(
		"X-Transmission-Session-Id",
	) != "backend-handshake-id" {

		t.Fatal("Backend handshake lost")
	}

	if _, valid := store.get(token); !valid {
		t.Fatal("409 incorrectly invalidated session")
	}

	status.Store(503)

	rec = execute()

	if rec.Code != 503 {
		t.Fatalf("Expected 503, got %d", rec.Code)
	}

	if _, valid := store.get(token); !valid {
		t.Fatal("503 incorrectly invalidated session")
	}

	status.Store(401)

	rec = execute()

	if rec.Code != 401 {
		t.Fatalf("Expected 401, got %d", rec.Code)
	}

	if _, valid := store.get(token); valid {
		t.Fatal("Backend 401 did not invalidate session")
	}

	if rec.Header().Get("WWW-Authenticate") != "" {
		t.Fatal("Backend authentication challenge leaked")
	}
}
