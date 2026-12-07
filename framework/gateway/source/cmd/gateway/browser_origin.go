package main

import (
	"crypto/sha256"
	"encoding/base64"
	"net/http"
	"net/url"
	"strings"
)

const originBootstrapJS = `
(function () {
    const current = new URL(window.location.href);
    current.searchParams.set(
        "gateway_origin",
        window.location.origin
    );
    window.location.replace(current.toString());
})();
`

func renderOriginBootstrap(w http.ResponseWriter) {
	hash := sha256.Sum256(
		[]byte(originBootstrapJS),
	)

	digest := base64.StdEncoding.EncodeToString(
		hash[:],
	)

	authPageHeaders(w)

	w.Header().Set(
		"Content-Security-Policy",
		"default-src 'none'; "+
			"script-src 'sha256-"+digest+"'; "+
			"frame-ancestors 'self'; "+
			"base-uri 'none'",
	)

	w.Header().Set(
		"Content-Type",
		"text/html; charset=utf-8",
	)

	w.WriteHeader(http.StatusOK)

	_, _ = w.Write([]byte(
		`<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width,initial-scale=1">
<title>Transmission EE</title>
</head>
<body>
<p>正在初始化应用登录环境...</p>
<noscript>请启用 JavaScript 后重新打开应用。</noscript>
<script>` + originBootstrapJS + `</script>
</body>
</html>`,
	))
}

func validateBrowserOrigin(
	r *http.Request,
	cfg Config,
	claimed string,
) string {

	if claimed == "" ||
		r.Header.Get("Sec-Fetch-Site") == "cross-site" {
		return ""
	}

	allowed := false

	for _, origin := range strings.Split(
		cfg.PublicOrigin, ",",
	) {
		if claimed == origin {
			allowed = true
			break
		}
	}

	if !allowed {
		return ""
	}

	u, err := url.Parse(claimed)

	if err != nil {
		return ""
	}

	if validatePublicOrigin(
		claimed, cfg.AllowHTTP,
	) != nil {
		return ""
	}

	values := r.Header.Values("Origin")

	if len(values) > 1 {
		return ""
	}

	// When a normal Origin exists, it must
	// match the browser-provided address.
	if len(values) == 1 &&
		values[0] != "null" &&
		values[0] != claimed {
		return ""
	}

	// fnOS may remove the port from Host.
	// Host checks restrict routing only:
	// they are not proof of client identity
	// or external TLS transport.
	host := r.Host

	if forwarded := r.Header.Get(
		"X-Forwarded-Host",
	); forwarded != "" {
		host = forwarded
	}

	if !strings.EqualFold(host, u.Host) &&
		!strings.EqualFold(host, u.Hostname()) {
		return ""
	}

	return claimed
}

func browserLoginOrigin(
	r *http.Request,
	cfg Config,
) string {

	var values []string

	if r.Method == http.MethodPost {
		values = r.PostForm["gateway_origin"]
	} else {
		values = r.URL.Query()["gateway_origin"]
	}

	if len(values) != 1 {
		return ""
	}

	return validateBrowserOrigin(
		r, cfg, values[0],
	)
}
