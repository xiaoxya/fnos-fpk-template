package main

import (
	"context"
	"encoding/base64"
	"net/http"
)

type sessionInvalidationKey struct{}

type sessionInvalidator func()

// Store the invalidation callback inside the request
// context. It is never transmitted as an HTTP header.

func withSessionInvalidator(
	r *http.Request,
	invalidate sessionInvalidator,
) *http.Request {

	ctx := context.WithValue(
		r.Context(),
		sessionInvalidationKey{},
		invalidate,
	)

	return r.WithContext(ctx)
}

// Only responses from the actual upstream proxy
// are allowed to invalidate authenticated sessions.

func handleUpstreamAuthentication(
	resp *http.Response,
) {

	if resp == nil || resp.Request == nil {
		return
	}

	invalidate, ok := resp.Request.Context().Value(
		sessionInvalidationKey{},
	).(sessionInvalidator)

	if !ok || invalidate == nil {
		return
	}

	// Never expose backend HTTP authentication
	// challenges to an application-session client.

	resp.Header.Del("WWW-Authenticate")
	resp.Header.Del("Proxy-Authenticate")

	if resp.StatusCode == http.StatusUnauthorized {

		invalidate()

		debugLog("Backend rejected application session")
	}
}

// Accept identical duplicate cookies, but reject
// conflicting values without choosing one arbitrarily.

func uniqueCookie(
	r *http.Request,
	name string,
) (*http.Cookie, bool) {

	var selected *http.Cookie

	count := 0

	for _, cookie := range r.Cookies() {

		if cookie.Name != name {
			continue
		}

		count++

		if selected == nil {
			selected = cookie
			continue
		}

		// Identical duplicates carry no ambiguity.
		// Conflicting cookie values remain rejected.
		if selected.Value != cookie.Value {

			debugLog(
				"[COOKIE-REJECT] conflicting-duplicate",
			)

			return nil, false
		}
	}

	if count > 1 {

		debugLog(
			"[COOKIE-COMPAT] identical duplicates count=%d",
			count,
		)
	}

	return selected, selected != nil
}

func validSessionToken(token string) bool {

	if len(token) != 43 {
		return false
	}

	raw, err := base64.RawURLEncoding.Strict().DecodeString(
		token,
	)

	return err == nil && len(raw) == 32
}

func uniqueSessionToken(
	r *http.Request,
	name string,
) string {

	cookie, ok := uniqueCookie(r, name)

	if !ok || !validSessionToken(cookie.Value) {
		return ""
	}

	return cookie.Value
}
