package main

import (
	"net/http"
	"strings"
)

// Limit candidate processing to avoid excessive
// session-store lookups from malicious requests.
const maxSessionCookieCandidates = 16

// resolveSessionCookies distinguishes stale cookies
// from conflicting active authenticated sessions.
func resolveSessionCookies(
	r *http.Request,
	cfg Config,
	store *SessionStore,
	name string,
	origin string,
) string {

	seen := make(map[string]bool)

	selected := ""
	count := 0
	active := 0
	stale := 0
	invalid := 0
	foreign := 0

	for _, cookie := range r.Cookies() {

		if cookie.Name != name {
			continue
		}

		count++

		if count > maxSessionCookieCandidates {
			debugLog("[SESSION-REJECT] too-many-cookies")
			return ""
		}

		value := cookie.Value

		if seen[value] {
			continue
		}

		seen[value] = true

		if !validSessionToken(value) {
			invalid++
			continue
		}

		session, ok := store.get(value)

		if !ok {
			stale++
			continue
		}

		// Bind authenticated requests to the original
		// browser origin, not merely the cookie name.
		if origin != "" {

			if session.Origin != origin {
				foreign++
				continue
			}

		} else {

			// Navigation may omit Origin.
			// Verify routing host and configured origin.
			if validateBrowserOrigin(
				r, cfg, session.Origin,
			) == "" {

				foreign++
				continue
			}
		}

		if session.Origin == "" ||
			sessionCookieName(
				originCookieConfig(cfg, session.Origin),
			) != name {

			foreign++
			continue
		}

		active++
		selected = value
	}

	debugLog(
		"[SESSION-DETAIL] cookies=%d active=%d stale=%d invalid=%d foreign=%d",
		count,
		active,
		stale,
		invalid,
		foreign,
	)

	if active != 1 {

		if active > 1 {
			debugLog(
				"[SESSION-REJECT] multiple-active-sessions",
			)
		}

		return ""
	}

	if count > 1 {
		debugLog(
			"[SESSION-COMPAT] single-active-session-selected",
		)
	}

	return selected
}

// Preserve HTTPS-first navigation behavior.
// Never fall back from a conflicting Secure cookie
// to an insecure HTTP session.
func resolveActiveSessionToken(
	r *http.Request,
	cfg Config,
	store *SessionStore,
) string {

	if len(r.Header.Values("Origin")) != 0 {

		origin := requestOrigin(r, cfg)

		if origin == "" {
			return ""
		}

		return resolveSessionCookies(
			r,
			cfg,
			store,
			sessionCookieName(
				originCookieConfig(cfg, origin),
			),
			origin,
		)
	}

	if strings.EqualFold(
		r.Header.Get("Sec-Fetch-Site"),
		"cross-site",
	) {
		return ""
	}

	secureCfg := cfg
	secureCfg.AllowHTTP = false

	secureName := sessionCookieName(secureCfg)

	for _, cookie := range r.Cookies() {

		if cookie.Name == secureName {

			return resolveSessionCookies(
				r,
				cfg,
				store,
				secureName,
				"",
			)
		}
	}

	if cfg.AllowHTTP {

		httpCfg := cfg
		httpCfg.AllowHTTP = true

		return resolveSessionCookies(
			r,
			cfg,
			store,
			sessionCookieName(httpCfg),
			"",
		)
	}

	return ""
}
