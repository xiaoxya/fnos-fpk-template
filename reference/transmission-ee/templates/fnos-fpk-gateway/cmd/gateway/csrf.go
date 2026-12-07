package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

const csrfLifetime = 5 * time.Minute
const csrfCapacity = 256

type LoginChallenge struct {
	Origin  string
	Expires time.Time
}

type ChallengeStore struct {
	mu     sync.Mutex
	items  map[string]LoginChallenge
	timers map[string]*time.Timer
}

func newChallengeStore() *ChallengeStore {
	return &ChallengeStore{
		items:  make(map[string]LoginChallenge),
		timers: make(map[string]*time.Timer),
	}
}

// Caller must hold the challenge-store mutex.
func (s *ChallengeStore) removeLocked(token string) {

	if timer, ok := s.timers[token]; ok {
		timer.Stop()
		delete(s.timers, token)
	}

	delete(s.items, token)
}

func (s *ChallengeStore) expire(token string) {

	s.mu.Lock()
	defer s.mu.Unlock()

	item, ok := s.items[token]

	if !ok {
		return
	}

	remaining := time.Until(item.Expires)

	if remaining <= 0 {
		s.removeLocked(token)
		return
	}

	s.timers[token] = time.AfterFunc(
		remaining,
		func() {
			s.expire(token)
		},
	)
}

func (s *ChallengeStore) clear() {

	s.mu.Lock()
	defer s.mu.Unlock()

	for token := range s.items {
		s.removeLocked(token)
	}
}

func (s *ChallengeStore) create(origin string) (string, bool) {
	token, err := randomToken()

	if err != nil {
		return "", false
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now()

	for key, item := range s.items {
		if !now.Before(item.Expires) {
			s.removeLocked(key)
		}
	}

	if len(s.items) >= csrfCapacity {
		return "", false
	}

	if _, exists := s.items[token]; exists {
		return "", false
	}

	s.items[token] = LoginChallenge{
		Origin:  origin,
		Expires: now.Add(csrfLifetime),
	}

	s.timers[token] = time.AfterFunc(
		csrfLifetime,
		func() {
			s.expire(token)
		},
	)

	return token, true
}

func (s *ChallengeStore) consume(token, origin string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()

	item, ok := s.items[token]

	if !ok {
		debugLog("[CSRF-DETAIL] challenge-not-found")
		return false
	}

	s.removeLocked(token)

	if !time.Now().Before(item.Expires) {
		debugLog("[CSRF-DETAIL] challenge-expired")
		return false
	}

	if item.Origin != origin {
		debugLog("[CSRF-DETAIL] challenge-origin-mismatch")
		return false
	}

	return true
}

// Forwarded information is used only to select a
// preconfigured origin and its cookie policy.
// It is not proof of client identity.

func selectLoginOrigin(r *http.Request, cfg Config) string {
	if r.Header.Get("Sec-Fetch-Site") == "cross-site" {
		return ""
	}

	values := r.Header.Values("Origin")

	if len(values) > 1 {
		return ""
	}

	if len(values) == 1 &&
		values[0] != "" &&
		values[0] != "null" {

		return requestOrigin(r, cfg)
	}

	proto := r.Header.Get("X-Forwarded-Proto")

	if proto != "http" && proto != "https" {
		return ""
	}

	host := r.Header.Get("X-Forwarded-Host")

	if host == "" {
		host = r.Host
	}

	var candidate string

	for _, origin := range strings.Split(cfg.PublicOrigin, ",") {
		u, err := url.Parse(origin)

		if err != nil || u.Scheme != proto {
			continue
		}

		if !strings.EqualFold(host, u.Host) &&
			!strings.EqualFold(host, u.Hostname()) {
			continue
		}

		if candidate != "" {
			return ""
		}

		candidate = origin
	}

	return candidate
}

func challengeCookieName(cfg Config) string {
	return sessionCookieName(cfg) + "_csrf"
}

// Each login challenge has an independent cookie name.
// Old fixed-name cookies cannot interfere with a new challenge.
func isolatedChallengeCookieName(cfg Config, token string) string {
	digest := sha256.Sum256([]byte(token))

	return fmt.Sprintf(
		"%s_%x",
		challengeCookieName(cfg),
		digest[:16],
	)
}

func expireChallengeCookie(cfg Config, token string) *http.Cookie {
	cookie := makeChallengeCookie(cfg, token)

	cookie.Value = ""
	cookie.MaxAge = -1
	cookie.Expires = time.Unix(1, 0)

	return cookie
}

func makeChallengeCookie(cfg Config, token string) *http.Cookie {
	return &http.Cookie{
		Name:     isolatedChallengeCookieName(cfg, token),
		Value:    token,
		Path:     cfg.Prefix + "/",
		HttpOnly: true,
		Secure:   !cfg.AllowHTTP,
		SameSite: http.SameSiteStrictMode,
		MaxAge:   int(csrfLifetime.Seconds()),
	}
}

func verifyLoginChallenge(
	r *http.Request,
	cfg Config,
	store *ChallengeStore,
	origin string,
) bool {

	if origin == "" {
		debugLog("[CSRF-DETAIL] missing-origin")
		return false
	}

	values := r.PostForm["csrf_token"]

	if len(values) != 1 || !validSessionToken(values[0]) {
		debugLog(
			"[CSRF-DETAIL] invalid-form-token count=%d",
			len(values),
		)
		return false
	}

	token := values[0]

	originCfg := originCookieConfig(cfg, origin)
	name := isolatedChallengeCookieName(originCfg, token)

	count := 0

	for _, cookie := range r.Cookies() {
		if cookie.Name == name {
			count++
		}
	}

	debugLog(
		"[CSRF-DETAIL] origin=%q secure=%t cookie_count=%d fetch_site=%q",
		origin,
		!originCfg.AllowHTTP,
		count,
		r.Header.Get("Sec-Fetch-Site"),
	)

	if count == 0 {
		debugLog("[CSRF-DETAIL] missing-cookie")
		return false
	}

	if count > 1 {
		debugLog(
			"[CSRF-DETAIL] duplicate-cookie count=%d",
			count,
		)
	}

	cookie, ok := uniqueCookie(r, name)

	if !ok {
		debugLog("[CSRF-DETAIL] invalid-cookie")
		return false
	}

	if subtle.ConstantTimeCompare(
		[]byte(cookie.Value),
		[]byte(token),
	) != 1 {
		debugLog("[CSRF-DETAIL] cookie-token-mismatch")
		return false
	}

	return store.consume(token, origin)
}
