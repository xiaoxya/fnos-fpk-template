package main

import (
	"html/template"
	"net/http"
)

type LoginPageData struct {
	Origin    string
	CSRFToken string
	Title     string
	Action    string
	Message   string
	Version   string
}

var loginPage = template.Must(
	template.New("login").Parse(`
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width, initial-scale=1">
<title>{{.Title}}</title>
<style>
* {
    box-sizing:border-box;
}
body {
    margin:0;
    background:#f4f6f9;
    color:#182230;
    font-family:system-ui,-apple-system,
    BlinkMacSystemFont,sans-serif;
    padding:24px;
}
.container {
    max-width:420px;
    margin:40px auto;
}
.card {
    background:#fff;
    border-radius:22px;
    padding:28px;
    box-shadow:0 8px 32px #1522380d;
}
.logo {
    width:72px;
    height:72px;
    margin:0 auto 20px;
    border-radius:20px;
    background:#e8f1ff;
    color:#2874d5;
    line-height:72px;
    text-align:center;
    font-size:36px;
}
h1 {
    font-size:26px;
    text-align:center;
    margin:12px 0;
}
.subtitle {
    color:#64748b;
    text-align:center;
    margin-bottom:32px;
}
label {
    display:block;
    font-size:14px;
    font-weight:600;
    margin:18px 0 8px;
}
input {
    width:100%;
    padding:14px;
    font-size:16px;
    border:1px solid #d9e1eb;
    border-radius:10px;
    background:#f9fafc;
    color:#182230;
}
input:focus {
    outline:2px solid #83b5fa;
    border-color:#2874d5;
}
button {
    width:100%;
    margin-top:24px;
    padding:15px;
    font-size:16px;
    font-weight:600;
    background:#2874d5;
    color:white;
    border:none;
    border-radius:10px;
}
.message {
    background:#fff0f0;
    color:#b42318;
    font-size:14px;
    padding:12px;
    border-radius:8px;
}
.hint {
    text-align:center;
    color:#64748b;
    font-size:13px;
    margin-top:20px;
}
.footer {
    text-align:center;
    color:#94a3b8;
    font-size:12px;
    padding:24px;
}
@media (prefers-color-scheme:dark) {
    body {
        background:#111827;
        color:#e5e7eb;
    }
    .card {
        background:#1f2937;
    }
    input {
        background:#111827;
        color:#e5e7eb;
        border-color:#374151;
    }
    .subtitle,.hint {
        color:#9ca3af;
    }
}
</style>
</head>
<body>
<div class="container">
<div class="card">
    <div class="logo">&#8595;</div>
    <h1>{{.Title}}</h1>
    <div class="subtitle">飞牛 NAS 应用登录</div>

    {{if .Message}}
    <div class="message">{{.Message}}</div>
    {{end}}

    <form method="POST" action="{{.Action}}">
        <input type="hidden"
            name="gateway_origin"
            value="{{.Origin}}">
        <input type="hidden"
            name="csrf_token"
            value="{{.CSRFToken}}">
        <label for="username">用户名</label>
        <input id="username"
            name="username"
            type="text"
            autocomplete="username"
            maxlength="128"
            required>

        <label for="password">密码</label>
        <input id="password"
            name="password"
            type="password"
            autocomplete="current-password"
            maxlength="1024"
            required>

        <button type="submit">登录应用</button>
    </form>

    <div class="hint">
        请使用原有应用账户登录
    </div>
</div>
<div class="footer">
    fnOS Gateway {{.Version}}
</div>
</div>
</body>
</html>
`))

func authPageHeaders(w http.ResponseWriter) {
	w.Header().Set(
		"Cache-Control",
		"no-store",
	)

	w.Header().Set(
		"X-Content-Type-Options",
		"nosniff",
	)

	w.Header().Set(
		"X-Frame-Options",
		"SAMEORIGIN",
	)

	w.Header().Set(
		"Referrer-Policy",
		"no-referrer",
	)

	w.Header().Set(
		"Content-Security-Policy",
		"default-src 'none'; "+
			"style-src 'unsafe-inline'; "+
			"form-action 'self'; "+
			"frame-ancestors 'self'; "+
			"base-uri 'none'",
	)
}

func renderLogin(
	w http.ResponseWriter,
	cfg Config,
	status int,
	message string,
	csrfToken string,
	origin string,
) {
	authPageHeaders(w)

	w.Header().Set(
		"Content-Type",
		"text/html; charset=utf-8",
	)

	w.WriteHeader(status)

	_ = loginPage.Execute(
		w,
		LoginPageData{
			CSRFToken: csrfToken,
			Origin:    origin,
			Title:     cfg.Title,
			Action:    cfg.Prefix + "/_auth/login",
			Message:   message,
			Version:   version,
		},
	)
}
