package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func proxyConfig(upstream string) Config {
	return Config{
		Mode:     "proxy",
		Socket:   "/tmp/gateway-proxy.sock",
		Prefix:   "/app/gateway-test",
		Title:    "Gateway Proxy",
		Upstream: upstream,
		Entry:    "/",
	}
}

func TestProxyHTTP(t *testing.T) {
	upstream := httptest.NewServer(
		http.HandlerFunc(
			func(w http.ResponseWriter, r *http.Request) {
				switch r.URL.Path {

				case "/":
					w.Write([]byte("upstream connected"))

				case "/api":
					w.Write([]byte(r.URL.RawQuery))

				case "/rpc":
					w.Header().Set(
						"X-Transmission-Session-Id",
						"test-session",
					)
					w.WriteHeader(409)

				case "/auth":
					w.Header().Set(
						"WWW-Authenticate",
						`Basic realm="Test"`,
					)
					w.WriteHeader(401)

				case "/redirect":
					http.Redirect(
						w,
						r,
						"/target?test=1",
						302,
					)

				case "/external":
					http.Redirect(
						w,
						r,
						"https://example.com/",
						302,
					)

				case "/echo":
					io.Copy(w, r.Body)

				case "/cookies":
					if r.Header.Get("Cookie") != "" ||
						r.Header.Get("Authorization") != "" ||
						r.Header.Get("X-FnOS-Token") != "" ||
						r.Header.Get("X-Forwarded-For") != "" {

						w.WriteHeader(500)
						return
					}

					w.Header().Set(
						"Set-Cookie",
						"upstream=secret",
					)

					w.Header().Set(
						"Clear-Site-Data",
						`"cookies"`,
					)

					w.Write([]byte("isolated"))

				default:
					http.NotFound(w, r)
				}
			},
		),
	)

	defer upstream.Close()

	cfg := proxyConfig(upstream.URL)

	handler, err := newProxyHandler(cfg)

	if err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		path string
		code int
	}{
		{"/", 404},
		{cfg.Prefix, 307},
		{cfg.Prefix + "/", 200},
		{cfg.Prefix + "/api?a=1", 200},
		{cfg.Prefix + "/rpc", 409},
		{cfg.Prefix + "/auth", 401},
		{cfg.Prefix + "/redirect", 302},
		{cfg.Prefix + "/external", 502},
		{cfg.Prefix + "/cookies", 200},
		{cfg.Prefix + "/missing", 404},
		{cfg.Prefix + "-other/", 404},
		{cfg.Prefix + "/../test", 400},
	}

	for _, tc := range cases {
		t.Run(tc.path, func(t *testing.T) {
			req := httptest.NewRequest(
				"GET",
				tc.path,
				nil,
			)

			req.Header.Set(
				"Cookie",
				"fnos-session=private",
			)

			req.Header.Set(
				"Authorization",
				"Bearer private-platform-token",
			)

			req.Header.Set(
				"X-FnOS-Token",
				"private",
			)

			req.Header.Set(
				"X-Forwarded-For",
				"192.0.2.10",
			)

			rec := httptest.NewRecorder()

			handler.ServeHTTP(rec, req)

			if rec.Code != tc.code {
				t.Fatalf(
					"expected %d, got %d",
					tc.code,
					rec.Code,
				)
			}

			switch tc.path {

			case cfg.Prefix + "/rpc":
				if rec.Header().Get(
					"X-Transmission-Session-Id",
				) != "test-session" {
					t.Fatal("RPC session header lost")
				}

			case cfg.Prefix + "/auth":
				if rec.Header().Get(
					"WWW-Authenticate",
				) == "" {
					t.Fatal("authentication header lost")
				}

			case cfg.Prefix + "/redirect":
				if rec.Header().Get(
					"Location",
				) != cfg.Prefix+"/target?test=1" {
					t.Fatal("redirect rewrite failed")
				}

			case cfg.Prefix + "/cookies":
				if rec.Header().Get("Set-Cookie") != "" ||
					rec.Header().Get("Clear-Site-Data") != "" {

					t.Fatal("unsafe response header")
				}

			case cfg.Prefix + "/api?a=1":
				if rec.Body.String() != "a=1" {
					t.Fatal("query parameters lost")
				}
			}
		})
	}

	req := httptest.NewRequest(
		"POST",
		cfg.Prefix+"/echo",
		strings.NewReader(`{"method":"test"}`),
	)

	req.Header.Set(
		"Content-Type",
		"application/json",
	)

	rec := httptest.NewRecorder()

	handler.ServeHTTP(rec, req)

	if rec.Code != 200 ||
		rec.Body.String() != `{"method":"test"}` {

		t.Fatal("POST forwarding failed")
	}
}

func TestInvalidUpstream(t *testing.T) {
	for _, upstream := range []string{
		"http://192.168.1.1:8080",
		"http://0.0.0.0:8080",
		"http://example.com:80",
		"https://127.0.0.1:8080",
		"http://127.0.0.1:99999",
		"http://127.0.0.1",
		"http://user:pass@127.0.0.1:80",
		"http://127.0.0.1:80/path",
	} {
		if _, err := validateUpstream(
			upstream,
		); err == nil {

			t.Errorf(
				"unsafe upstream accepted: %s",
				upstream,
			)
		}
	}
}

func TestProxyUnavailable(t *testing.T) {
	upstream := httptest.NewServer(
		http.HandlerFunc(
			func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(200)
			},
		),
	)

	cfg := proxyConfig(upstream.URL)

	upstream.Close()

	handler, err := newProxyHandler(cfg)

	if err != nil {
		t.Fatal(err)
	}

	rec := httptest.NewRecorder()

	req := httptest.NewRequest(
		"GET",
		cfg.Prefix+"/",
		nil,
	)

	handler.ServeHTTP(rec, req)

	if rec.Code != 502 {
		t.Fatalf(
			"expected 502, got %d",
			rec.Code,
		)
	}
}
