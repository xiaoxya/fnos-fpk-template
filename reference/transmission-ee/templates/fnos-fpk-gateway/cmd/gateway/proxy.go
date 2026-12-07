package main

import (
	"fmt"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"path"
	"strconv"
	"strings"
	"time"
)

const maxRequestBody = 32 << 20

func validateUpstream(raw string) (*url.URL, error) {
	u, err := url.Parse(raw)

	if err != nil {
		return nil, err
	}

	if u.Scheme != "http" {
		return nil, fmt.Errorf(
			"upstream scheme must be http",
		)
	}

	if u.Hostname() != "127.0.0.1" {
		return nil, fmt.Errorf(
			"upstream must use IPv4 loopback",
		)
	}

	port, err := strconv.Atoi(u.Port())

	if err != nil || port < 1 || port > 65535 {
		return nil, fmt.Errorf(
			"invalid upstream port",
		)
	}

	if u.User != nil ||
		u.RawQuery != "" ||
		u.Fragment != "" ||
		(u.Path != "" && u.Path != "/") {

		return nil, fmt.Errorf(
			"upstream must contain only scheme, host and port",
		)
	}

	u.Path = ""

	return u, nil
}

func safePath(p string) bool {
	if !strings.HasPrefix(p, "/") ||
		strings.Contains(p, "\\") ||
		strings.Contains(p, "//") ||
		strings.Contains(p, "%") {

		return false
	}

	for _, segment := range strings.Split(p, "/") {
		if segment == "." || segment == ".." {
			return false
		}

		for _, c := range segment {
			if c < 32 || c == 127 {
				return false
			}
		}
	}

	return true
}

func validateEntry(entry string) error {
	if !safePath(entry) ||
		strings.ContainsAny(entry, "?#") {

		return fmt.Errorf("invalid entry path")
	}

	return nil
}

func validateProxyConfig(cfg Config) error {
	if cfg.Mode != "test" && cfg.Mode != "proxy" {
		return fmt.Errorf(
			"mode must be test or proxy",
		)
	}

	if cfg.Mode == "test" {
		return nil
	}

	if _, err := validateUpstream(
		cfg.Upstream,
	); err != nil {
		return err
	}

	return validateEntry(cfg.Entry)
}

func copyAllowedHeaders(h http.Header) http.Header {
	result := make(http.Header)

	allowed := []string{
		"Accept",
		"Accept-Language",
		"Content-Type",
		"Content-Encoding",
		"User-Agent",
		"Range",
		"If-Range",
		"If-None-Match",
		"If-Modified-Since",
		"X-Transmission-Session-Id",
		"X-Requested-With",
	}

	for _, name := range allowed {
		for _, value := range h.Values(name) {
			result.Add(name, value)
		}
	}

	return result
}

func rewriteRedirect(
	resp *http.Response,
	prefix string,
	target *url.URL,
) error {
	location := resp.Header.Get("Location")

	if location == "" {
		return nil
	}

	ref, err := url.Parse(location)

	if err != nil {
		return fmt.Errorf("invalid redirect")
	}

	resolved := resp.Request.URL.ResolveReference(ref)

	if resolved.Scheme != target.Scheme ||
		resolved.Host != target.Host ||
		resolved.User != nil {

		return fmt.Errorf(
			"external upstream redirect blocked",
		)
	}

	if !safePath(resolved.Path) {
		return fmt.Errorf("unsafe redirect path")
	}

	result := &url.URL{
		Path:     prefix + resolved.Path,
		RawQuery: resolved.RawQuery,
		Fragment: resolved.Fragment,
	}

	resp.Header.Set(
		"Location",
		result.String(),
	)

	return nil
}

func newProxyHandler(
	cfg Config,
) (http.Handler, error) {
	adapter, err := getAdapter(cfg.Adapter)

	if err != nil {
		return nil, err
	}

	target, err := validateUpstream(cfg.Upstream)

	if err != nil {
		return nil, err
	}

	if err := validateEntry(cfg.Entry); err != nil {
		return nil, err
	}

	transport := &http.Transport{
		Proxy: nil,

		DialContext: (&net.Dialer{
			Timeout:   5 * time.Second,
			KeepAlive: 30 * time.Second,
		}).DialContext,

		MaxIdleConns:          32,
		MaxIdleConnsPerHost:   16,
		MaxConnsPerHost:       32,
		IdleConnTimeout:       30 * time.Second,
		ResponseHeaderTimeout: 30 * time.Second,
		DisableCompression:    true,
	}

	proxy := &httputil.ReverseProxy{
		Transport: transport,

		Rewrite: func(req *httputil.ProxyRequest) {
			p := strings.TrimPrefix(
				req.In.URL.Path,
				cfg.Prefix,
			)

			req.SetURL(target)

			req.Out.URL.Path = p
			req.Out.URL.RawPath = ""

			// Deliberately do not forward platform
			// cookies or authentication credentials.
			req.Out.Header = copyAllowedHeaders(
				req.Out.Header,
			)

			// The inbound request has already been checked
			// by the adapter. Preserve only explicitly
			// generated application authentication.
			if adapter.Name() == "transmission" {
				if value := req.In.Header.Get("Authorization"); value != "" {
					req.Out.Header.Set("Authorization", value)
				}
			}

			req.Out.Host = target.Host
		},

		ModifyResponse: func(resp *http.Response) error {

			handleUpstreamAuthentication(resp)

			// Cookie-based application sessions will
			// require a dedicated application adapter.
			resp.Header.Del("Set-Cookie")

			// Do not allow the upstream application
			// to clear the shared fnOS origin storage.
			resp.Header.Del("Clear-Site-Data")

			resp.Header.Set(
				"X-Content-Type-Options",
				"nosniff",
			)

			resp.Header.Set(
				"Cache-Control",
				"no-store",
			)

			return rewriteRedirect(
				resp,
				cfg.Prefix,
				target,
			)
		},

		ErrorHandler: func(
			w http.ResponseWriter,
			r *http.Request,
			err error,
		) {
			log.Printf(
				"upstream request failed: %v",
				err,
			)

			http.Error(
				w,
				"Gateway upstream unavailable",
				http.StatusBadGateway,
			)
		},
	}

	return http.HandlerFunc(
		func(w http.ResponseWriter, r *http.Request) {
			p := r.URL.Path

			if p != cfg.Prefix &&
				!strings.HasPrefix(
					p,
					cfg.Prefix+"/",
				) {

				http.NotFound(w, r)
				return
			}

			if !safePath(p) {
				http.Error(
					w,
					"Invalid request path",
					http.StatusBadRequest,
				)
				return
			}

			// Encoded path separators are not allowed
			// in this first proxy implementation.
			escaped := strings.ToLower(
				r.URL.EscapedPath(),
			)

			if strings.Contains(escaped, "%2f") ||
				strings.Contains(escaped, "%5c") {

				http.Error(
					w,
					"Invalid encoded path",
					http.StatusBadRequest,
				)
				return
			}

			switch r.Method {

			case http.MethodGet,
				http.MethodHead,
				http.MethodPost,
				http.MethodPut,
				http.MethodPatch,
				http.MethodDelete,
				http.MethodOptions:

			default:

				http.Error(
					w,
					"Method Not Allowed",
					http.StatusMethodNotAllowed,
				)
				return
			}

			// WebSocket upgrades are not enabled
			// until dedicated tests are completed.
			if r.Header.Get("Upgrade") != "" {
				http.Error(
					w,
					"Protocol upgrade not supported",
					http.StatusNotImplemented,
				)
				return
			}

			switch p {

			case cfg.Prefix:

				http.Redirect(
					w,
					r,
					cfg.Prefix+"/",
					http.StatusTemporaryRedirect,
				)
				return

			case cfg.Prefix + "/health":

				newHandler(cfg).ServeHTTP(w, r)
				return

			case cfg.Prefix + "/":

				if cfg.Entry != "/" {
					dest := &url.URL{
						Path:     cfg.Prefix + cfg.Entry,
						RawQuery: r.URL.RawQuery,
					}

					http.Redirect(
						w,
						r,
						dest.String(),
						http.StatusTemporaryRedirect,
					)

					return
				}
			}

			if r.ContentLength > maxRequestBody {
				http.Error(
					w,
					"Request body too large",
					http.StatusRequestEntityTooLarge,
				)
				return
			}

			if r.Body != nil {
				r.Body = http.MaxBytesReader(
					w,
					r.Body,
					maxRequestBody,
				)
			}

			upstreamPath := strings.TrimPrefix(
				r.URL.Path,
				cfg.Prefix,
			)

			if !adapter.AllowPath(upstreamPath) {
				http.NotFound(w, r)
				return
			}

			// Do not modify the original platform request.
			appRequest := r.Clone(r.Context())

			if adapter.Name() == "transmission" {
				switch {
				case upstreamPath == "/transmission/rpc":
					if r.Method != http.MethodPost {
						w.Header().Set("Allow", "POST")
						http.Error(
							w,
							"Method Not Allowed",
							http.StatusMethodNotAllowed,
						)
						return
					}

				default:
					if r.Method != http.MethodGet &&
						r.Method != http.MethodHead {

						w.Header().Set("Allow", "GET, HEAD")
						http.Error(
							w,
							"Method Not Allowed",
							http.StatusMethodNotAllowed,
						)
						return
					}
				}
			}

			if err := adapter.PrepareRequest(appRequest); err != nil {
				http.Error(
					w,
					"Invalid application authentication",
					http.StatusBadRequest,
				)
				return
			}

			proxy.ServeHTTP(w, appRequest)
		},
	), nil
}

func selectHandler(
	cfg Config,
) (http.Handler, error) {
	if cfg.SetupPage {
		if cfg.Mode != "test" ||
			cfg.AuthMode != "none" {
			return nil, fmt.Errorf(
				"setup-page requires test mode and no authentication middleware",
			)
		}

		return newSetupHandler(cfg), nil
	}

	if cfg.Mode == "proxy" {
		return newProxyHandler(cfg)
	}

	return newHandler(cfg), nil
}

// Used by adapters when validating entry paths.
func cleanEntry(p string) string {
	if p == "" {
		return "/"
	}

	cleaned := path.Clean(p)

	if strings.HasSuffix(p, "/") &&
		cleaned != "/" {

		cleaned += "/"
	}

	return cleaned
}
