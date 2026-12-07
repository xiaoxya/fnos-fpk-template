package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"mime"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

type LoginLimiter struct {
	mu       sync.Mutex
	attempts []time.Time
}

func (l *LoginLimiter) allow() bool {
	l.mu.Lock()
	defer l.mu.Unlock()

	now := time.Now()

	cutoff := now.Add(-time.Minute)

	for len(l.attempts) > 0 &&
		l.attempts[0].Before(cutoff) {

		l.attempts = l.attempts[1:]
	}

	if len(l.attempts) >= 5 {
		return false
	}

	l.attempts = append(l.attempts, now)

	return true
}

func applicationCookieName(prefix string) string {
	sum := sha256.Sum256([]byte(prefix))

	return fmt.Sprintf(
		"fpk_session_%x",
		sum[:8],
	)
}

func validatePublicOrigin(
	raw string,
	allowHTTP bool,
) error {
	u, err := url.Parse(raw)

	if err != nil {
		return err
	}

	if u.Hostname() == "" ||
		u.User != nil ||
		u.Path != "" ||
		u.RawQuery != "" ||
		u.Fragment != "" ||
		u.ForceQuery {

		return fmt.Errorf(
			"invalid public origin",
		)
	}

	if u.Scheme == "https" {
		return nil
	}

	if allowHTTP && u.Scheme == "http" {
		return nil
	}

	return fmt.Errorf(
		"HTTPS public origin is required",
	)
}

func validatePublicOrigins(cfg Config) error {
	seen := make(map[string]bool)

	for _, origin := range strings.Split(cfg.PublicOrigin, ",") {
		if origin == "" || seen[origin] {
			return fmt.Errorf("empty or duplicate public origin")
		}

		if err := validatePublicOrigin(origin, cfg.AllowHTTP); err != nil {
			return err
		}

		seen[origin] = true
	}

	return nil
}

func requestOrigin(r *http.Request, cfg Config) string {
	values := r.Header.Values("Origin")
	fetchSite := r.Header.Get("Sec-Fetch-Site")

	debugLog(
		"method=%q path=%q origin_count=%d fetch_site=%q",
		r.Method,
		r.URL.Path,
		len(values),
		fetchSite,
	)

	if len(values) != 1 {
		debugLog("Origin rejected: missing or multiple values")
		return ""
	}

	if fetchSite == "cross-site" {
		debugLog("Origin rejected: cross-site request")
		return ""
	}

	for _, origin := range strings.Split(cfg.PublicOrigin, ",") {
		if values[0] == origin {
			debugLog("Origin accepted: %q", origin)
			return origin
		}
	}

	debugLog("Origin rejected: address not allowed")

	return ""
}

func validOrigin(r *http.Request, cfg Config) bool {
	return requestOrigin(r, cfg) != ""
}

func originCookieConfig(cfg Config, origin string) Config {
	result := cfg
	result.PublicOrigin = origin
	result.AllowHTTP = strings.HasPrefix(origin, "http://")
	return result
}

func sessionCookieName(cfg Config) string {
	name := applicationCookieName(cfg.Prefix)

	if cfg.AllowHTTP {
		return name + "_http"
	}

	return name
}

func makeSessionCookie(
	cfg Config,
	token string,
	maxAge int,
) *http.Cookie {

	return &http.Cookie{
		Name:     sessionCookieName(cfg),
		Value:    token,
		Path:     cfg.Prefix + "/",
		HttpOnly: true,
		Secure:   !cfg.AllowHTTP,
		SameSite: http.SameSiteStrictMode,
		MaxAge:   maxAge,
	}
}

func readSessionToken(
	r *http.Request,
	cfg Config,
) string {

	if len(r.Header.Values("Origin")) != 0 {

		origin := requestOrigin(r, cfg)

		if origin == "" {
			return ""
		}

		return uniqueSessionToken(
			r,
			sessionCookieName(
				originCookieConfig(cfg, origin),
			),
		)
	}

	// Navigation and static resources may omit Origin.
	// Preserve the existing HTTPS-first policy.

	secureCfg := cfg
	secureCfg.AllowHTTP = false

	secureName := sessionCookieName(secureCfg)

	secureCount := 0

	for _, cookie := range r.Cookies() {
		if cookie.Name == secureName {
			secureCount++
		}
	}

	if secureCount > 0 {
		return uniqueSessionToken(r, secureName)
	}

	if cfg.AllowHTTP {

		httpCfg := cfg
		httpCfg.AllowHTTP = true

		return uniqueSessionToken(
			r,
			sessionCookieName(httpCfg),
		)
	}

	return ""
}

func verifyTransmissionCredentials(
	ctx context.Context,
	cfg Config,
	username string,
	password string,
) bool {

	target, err := validateUpstream(
		cfg.Upstream,
	)

	if err != nil {
		return false
	}

	rpcURL := target.String() + "/transmission/rpc"

	client := &http.Client{
		Timeout: 5 * time.Second,

		CheckRedirect: func(
			req *http.Request,
			via []*http.Request,
		) error {
			return http.ErrUseLastResponse
		},

		Transport: &http.Transport{
			Proxy: nil,
		},
	}

	defer client.CloseIdleConnections()

	payload := []byte(
		`{"method":"session-get","arguments":{"fields":["version"]}}`,
	)

	send := func(
		withAuth bool,
		sessionID string,
	) (*http.Response, error) {

		req, err := http.NewRequestWithContext(
			ctx,
			http.MethodPost,
			rpcURL,
			bytes.NewReader(payload),
		)

		if err != nil {
			return nil, err
		}

		req.Header.Set(
			"Content-Type",
			"application/json",
		)

		if withAuth {
			req.SetBasicAuth(
				username,
				password,
			)
		}

		if sessionID != "" {
			req.Header.Set(
				"X-Transmission-Session-Id",
				sessionID,
			)
		}

		return client.Do(req)
	}

	// Fail closed if upstream authentication
	// is disabled or the endpoint is unexpected.
	resp, err := send(false, "")

	if err != nil {
		return false
	}

	status := resp.StatusCode
	resp.Body.Close()

	if status != http.StatusUnauthorized {
		return false
	}

	resp, err = send(true, "")

	if err != nil {
		return false
	}

	status = resp.StatusCode

	sessionID := resp.Header.Get(
		"X-Transmission-Session-Id",
	)

	resp.Body.Close()

	if status != http.StatusConflict ||
		sessionID == "" {

		return false
	}

	resp, err = send(true, sessionID)

	if err != nil {
		return false
	}

	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return false
	}

	var result struct {
		Result string `json:"result"`

		Arguments struct {
			Version string `json:"version"`
		} `json:"arguments"`
	}

	err = json.NewDecoder(
		io.LimitReader(resp.Body, 65536),
	).Decode(&result)

	return err == nil &&
		result.Result == "success" &&
		result.Arguments.Version != ""
}

func newAuthenticatedHandler(
	cfg Config,
	next http.Handler,
) (http.Handler, error) {

	if cfg.AuthMode == "none" {
		return next, nil
	}

	if cfg.AuthMode != "basic-session" ||
		cfg.Mode != "proxy" ||
		cfg.Adapter != "transmission" {

		return nil, fmt.Errorf(
			"basic-session requires Transmission proxy mode",
		)
	}

	if err := validatePublicOrigins(cfg); err != nil {
		return nil, err
	}

	store := newSessionStore()
	challenges := newChallengeStore()

	render := func(
		w http.ResponseWriter,
		r *http.Request,
		status int,
		message string,
	) {
		if r.Method == http.MethodGet &&
			len(r.URL.Query()["gateway_origin"]) == 0 {

			renderOriginBootstrap(w)
			return
		}

		origin := browserLoginOrigin(r, cfg)

		if origin == "" {
			http.Error(w, "Unknown login origin", 403)
			return
		}

		token, ok := challenges.create(origin)

		if !ok {
			http.Error(w, "Login temporarily unavailable", 503)
			return
		}

		http.SetCookie(
			w,
			makeChallengeCookie(
				originCookieConfig(cfg, origin),
				token,
			),
		)

		renderLogin(w, cfg, status, message, token, origin)
	}
	limiter := &LoginLimiter{}

	loginPath := cfg.Prefix + "/_auth/login"

	logoutPath := cfg.Prefix + "/_auth/logout"

	statusPath := cfg.Prefix + "/_auth/status"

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

			if strings.Contains(
				strings.ToLower(
					r.URL.EscapedPath(),
				),
				"%2f",
			) {
				http.Error(
					w,
					"Invalid encoded path",
					http.StatusBadRequest,
				)
				return
			}

			// Test credentials must never be
			// supplied by production clients.
			if len(
				r.Header.Values(
					transmissionAuthHeader,
				),
			) != 0 {

				http.Error(
					w,
					"Explicit test credentials forbidden",
					http.StatusForbidden,
				)
				return
			}

			w.Header().Set(
				"Cache-Control",
				"no-store",
			)

			token := resolveActiveSessionToken(
				r, cfg, store,
			)

			if p == cfg.Prefix+"/health" {
				next.ServeHTTP(w, r)
				return
			}

			switch p {

			case loginPath:

				if r.Method == http.MethodGet {
					render(w, r, 200, "")
					return
				}

				if r.Method != http.MethodPost {
					http.Error(
						w,
						"Method Not Allowed",
						405,
					)
					return
				}

				mediaType, _, err := mime.ParseMediaType(
					r.Header.Get("Content-Type"),
				)

				if err != nil ||
					mediaType != "application/x-www-form-urlencoded" {

					http.Error(
						w,
						"Unsupported content type",
						415,
					)
					return
				}

				r.Body = http.MaxBytesReader(
					w,
					r.Body,
					8192,
				)

				if err := r.ParseForm(); err != nil {
					http.Error(
						w,
						"Invalid login form",
						400,
					)
					return
				}

				loginOrigin := browserLoginOrigin(r, cfg)

				if loginOrigin == "" {
					log.Printf("[LOGIN-REJECT] invalid browser origin")

					http.Error(
						w,
						"Origin rejected",
						http.StatusForbidden,
					)
					return
				}

				log.Printf(
					"[LOGIN-ORIGIN] selected=%q forwarded_proto=%q",
					loginOrigin,
					r.Header.Get("X-Forwarded-Proto"),
				)

				if !verifyLoginChallenge(
					r, cfg, challenges, loginOrigin,
				) {
					debugLog("[CSRF-REJECT] login challenge invalid")
					render(w, r, 403, "登录验证已过期，请重新提交。")
					return
				}

				http.SetCookie(
					w,
					expireChallengeCookie(
						originCookieConfig(cfg, loginOrigin),
						r.PostForm.Get("csrf_token"),
					),
				)

				debugLog("[CSRF-ACCEPT] login origin=%q", loginOrigin)

				username := r.PostForm.Get(
					"username",
				)

				password := r.PostForm.Get(
					"password",
				)

				if username == "" ||
					password == "" ||
					len(username) > 128 ||
					len(password) > 1024 ||
					strings.ContainsAny(
						username,
						":\r\n\x00",
					) ||
					strings.ContainsAny(
						password,
						"\r\n\x00",
					) {

					render(w, r, 400,
						"请输入有效的用户名和密码。",
					)
					return
				}

				if !limiter.allow() {
					w.Header().Set(
						"Retry-After",
						"60",
					)

					render(w, r, 429,
						"登录尝试过于频繁，请稍后重试。",
					)
					return
				}

				if !verifyTransmissionCredentials(
					r.Context(),
					cfg,
					username,
					password,
				) {

					render(w, r, 401,
						"登录失败，请检查账户、密码及后端服务。",
					)
					return
				}

				debugLog("[LOGIN-BACKEND-ACCEPT] credentials verified")

				auth := "Basic " +
					base64.StdEncoding.EncodeToString(
						[]byte(
							username+":"+password,
						),
					)

				// Replace only the session belonging to this Origin.
				loginToken := resolveSessionCookies(
					r,
					cfg,
					store,
					sessionCookieName(
						originCookieConfig(cfg, loginOrigin),
					),
					loginOrigin,
				)

				if existing, ok := store.get(loginToken); ok &&
					existing.Origin == loginOrigin {

					store.remove(loginToken)
				}

				newToken, err := store.createForOrigin(
					auth,
					loginOrigin,
				)

				if err != nil {
					render(w, r, 503,
						"当前会话数量过多，请稍后重试。",
					)
					return
				}

				debugLog("[LOGIN-SESSION-CREATED] origin=%q", loginOrigin)

				http.SetCookie(
					w,
					makeSessionCookie(
						originCookieConfig(cfg, loginOrigin),
						newToken,
						int(
							sessionLifetime.Seconds(),
						),
					),
				)

				http.Redirect(
					w, r,
					cfg.Prefix+cfg.Entry,
					http.StatusSeeOther,
				)

				return

			case logoutPath:

				if r.Method != http.MethodPost ||
					!validOrigin(r, cfg) {

					http.Error(
						w,
						"Logout request rejected",
						403,
					)
					return
				}

				store.remove(token)

				http.SetCookie(
					w,
					makeSessionCookie(
						originCookieConfig(cfg, requestOrigin(r, cfg)), "", -1,
					),
				)

				http.Redirect(
					w, r, loginPath,
					http.StatusSeeOther,
				)

				return

			case cfg.Prefix + "/_auth/account":

				if r.Method != http.MethodGet {

					w.Header().Set("Allow", "GET")

					http.Error(
						w,
						"Method Not Allowed",
						http.StatusMethodNotAllowed,
					)

					return
				}

				_, authenticated := store.get(token)

				renderAccountPage(
					w,
					cfg,
					authenticated,
				)

				return

			case statusPath:

				if r.Method != http.MethodGet {
					http.Error(
						w,
						"Method Not Allowed",
						405,
					)
					return
				}

				_, valid := store.get(token)

				w.Header().Set(
					"Content-Type",
					"application/json",
				)

				if !valid {
					w.WriteHeader(401)
				}

				_ = json.NewEncoder(w).Encode(
					map[string]bool{
						"authenticated": valid,
					},
				)

				return
			}

			session, ok := store.get(token)

			if !ok {

				if r.Method == http.MethodGet &&
					(p == cfg.Prefix ||
						p == cfg.Prefix+"/" ||
						p == cfg.Prefix+cfg.Entry) {

					render(w, r, http.StatusOK, "")

				} else {

					http.Error(
						w,
						"Application login required",
						401,
					)
				}

				return
			}

			// Transmission RPC is a POST endpoint.
			// Reject cross-origin and missing-origin
			// state-changing requests.
			if r.Method != http.MethodGet &&
				r.Method != http.MethodHead {

				if session.Origin != requestOrigin(r, cfg) {
					log.Printf(
						"[RPC-ORIGIN-REJECT] origin=%q",
						r.Header.Get("Origin"),
					)
					http.Error(w, "Session origin mismatch", 403)
					return
				}

				if !validOrigin(r, cfg) {
					http.Error(
						w,
						"Origin rejected",
						403,
					)
					return
				}

				mediaType, _, err := mime.ParseMediaType(
					r.Header.Get("Content-Type"),
				)

				if err != nil ||
					mediaType != "application/json" {

					http.Error(
						w,
						"JSON request required",
						415,
					)
					return
				}
			}

			appRequest := r.Clone(
				r.Context(),
			)

			appRequest.Header.Del(
				"Authorization",
			)

			// Inject only credentials obtained from
			// our server-side authenticated session.
			appRequest.Header.Set(
				transmissionAuthHeader,
				session.Authorization,
			)

			appRequest = withSessionInvalidator(
				appRequest,
				func() {
					store.remove(token)
				},
			)

			next.ServeHTTP(w, appRequest)
		},
	), nil
}
