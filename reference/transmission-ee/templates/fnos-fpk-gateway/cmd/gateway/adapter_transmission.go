package main

import (
	"encoding/base64"
	"fmt"
	"net/http"
	"strings"
)

const transmissionAuthHeader = "X-FPK-Transmission-Authorization"

type TransmissionAdapter struct{}

func (TransmissionAdapter) Name() string {
	return "transmission"
}

func (TransmissionAdapter) AllowPath(p string) bool {

	if !safePath(p) {
		return false
	}

	switch p {

	case "/transmission/web",
		"/transmission/web/",
		"/transmission/rpc":

		return true
	}

	return strings.HasPrefix(
		p,
		"/transmission/web/",
	)
}

func (TransmissionAdapter) PrepareRequest(
	r *http.Request,
) error {

	// Never reuse fnOS platform Authorization.
	r.Header.Del("Authorization")

	values := r.Header.Values(
		transmissionAuthHeader,
	)

	r.Header.Del(
		transmissionAuthHeader,
	)

	if len(values) == 0 {
		return nil
	}

	if len(values) != 1 {
		return fmt.Errorf(
			"multiple authentication headers",
		)
	}

	value := values[0]

	if len(value) > 8192 ||
		!strings.HasPrefix(value, "Basic ") {

		return fmt.Errorf(
			"invalid application authentication",
		)
	}

	decoded, err := base64.StdEncoding.DecodeString(
		strings.TrimPrefix(value, "Basic "),
	)

	if err != nil {
		return fmt.Errorf(
			"invalid Basic authentication encoding",
		)
	}

	username, password, found := strings.Cut(
		string(decoded),
		":",
	)

	if !found ||
		username == "" ||
		password == "" ||
		strings.ContainsAny(
			username+password,
			"\r\n\x00",
		) {

		return fmt.Errorf(
			"invalid application credentials",
		)
	}

	r.SetBasicAuth(username, password)

	return nil
}
