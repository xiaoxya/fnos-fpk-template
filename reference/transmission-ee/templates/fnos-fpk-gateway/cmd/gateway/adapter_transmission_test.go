package main

import (
	"encoding/base64"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestTransmissionAllowedPaths(t *testing.T) {
	adapter := TransmissionAdapter{}

	cases := map[string]bool{
		"/transmission/web":              true,
		"/transmission/web/":             true,
		"/transmission/web/index.html":   true,
		"/transmission/web/vendors/a.js": true,
		"/transmission/rpc":              true,
		"/":                              false,
		"/admin":                         false,
		"/transmission/rpc/":             false,
		"/transmission/web-invalid":      false,
		"/transmission/web/../rpc":       false,
		"/transmission/web/../../etc":    false,
	}

	for p, expected := range cases {
		if adapter.AllowPath(p) != expected {
			t.Errorf(
				"path %s: expected %v",
				p,
				expected,
			)
		}
	}
}

func TestTransmissionAuthentication(t *testing.T) {

	upstream := httptest.NewServer(
		http.HandlerFunc(
			func(w http.ResponseWriter, r *http.Request) {

				user, password, valid := r.BasicAuth()

				if !valid ||
					user != "test-user" ||
					password != "test-password" {

					w.Header().Set(
						"WWW-Authenticate",
						`Basic realm="Transmission"`,
					)

					w.WriteHeader(401)
					return
				}

				if r.Header.Get("Cookie") != "" ||
					r.Header.Get(transmissionAuthHeader) != "" {

					t.Error(
						"unexpected credential forwarding",
					)

					w.WriteHeader(500)
					return
				}

				if r.URL.Path == "/transmission/rpc" {

					if r.Header.Get(
						"X-Transmission-Session-Id",
					) != "test-session" {

						w.Header().Set(
							"X-Transmission-Session-Id",
							"test-session",
						)

						w.WriteHeader(409)
						return
					}

					w.Write([]byte(
						`{"result":"success"}`,
					))

					return
				}

				w.Write([]byte(
					"Transmission Web",
				))
			},
		),
	)

	defer upstream.Close()

	cfg := proxyConfig(upstream.URL)

	cfg.Adapter = "transmission"
	cfg.Entry = "/transmission/web/"

	handler, err := newProxyHandler(cfg)

	if err != nil {
		t.Fatal(err)
	}

	auth := "Basic " +
		base64.StdEncoding.EncodeToString(
			[]byte("test-user:test-password"),
		)

	request := func(
		method, p string,
		authorized bool,
		session string,
	) *httptest.ResponseRecorder {

		req := httptest.NewRequest(
			method,
			cfg.Prefix+p,
			strings.NewReader(
				`{"method":"session-get"}`,
			),
		)

		req.Header.Set(
			"Authorization",
			"Bearer fnos-platform-private-token",
		)

		req.Header.Set(
			"Cookie",
			"fnos-session=private",
		)

		if authorized {
			req.Header.Set(
				transmissionAuthHeader,
				auth,
			)
		}

		if session != "" {
			req.Header.Set(
				"X-Transmission-Session-Id",
				session,
			)
		}

		rec := httptest.NewRecorder()

		handler.ServeHTTP(rec, req)

		return rec
	}

	if rec := request(
		"GET",
		"/transmission/web/",
		false,
		"",
	); rec.Code != 401 {
		t.Fatalf(
			"expected unauthenticated 401, got %d",
			rec.Code,
		)
	}

	if rec := request(
		"GET",
		"/transmission/web/",
		true,
		"",
	); rec.Code != 200 {
		t.Fatalf(
			"expected authenticated 200, got %d",
			rec.Code,
		)
	}

	rec := request(
		"POST",
		"/transmission/rpc",
		true,
		"",
	)

	if rec.Code != 409 {
		t.Fatalf(
			"expected RPC 409, got %d",
			rec.Code,
		)
	}

	session := rec.Header().Get(
		"X-Transmission-Session-Id",
	)

	if session != "test-session" {
		t.Fatal("RPC Session ID not preserved")
	}

	rec = request(
		"POST",
		"/transmission/rpc",
		true,
		session,
	)

	if rec.Code != 200 {
		t.Fatalf(
			"expected RPC 200, got %d",
			rec.Code,
		)
	}

	if rec := request(
		"GET",
		"/transmission/rpc",
		true,
		"",
	); rec.Code != 405 {
		t.Fatal("RPC method restriction failed")
	}

	if rec := request(
		"GET",
		"/admin",
		true,
		"",
	); rec.Code != 404 {
		t.Fatal("unrelated backend path exposed")
	}
}

func TestInvalidTransmissionAuth(t *testing.T) {

	adapter := TransmissionAdapter{}

	for _, value := range []string{
		"Bearer private-token",
		"Basic invalid-base64",
		"Basic ",
		"Basic " +
			base64.StdEncoding.EncodeToString(
				[]byte("user-without-password"),
			),
	} {

		req := httptest.NewRequest(
			"GET",
			"/",
			nil,
		)

		req.Header.Set(
			transmissionAuthHeader,
			value,
		)

		if adapter.PrepareRequest(req) == nil {
			t.Errorf(
				"invalid credentials accepted",
			)
		}
	}
}
