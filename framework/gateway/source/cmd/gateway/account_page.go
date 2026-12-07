package main

import (
	"crypto/sha256"
	"encoding/base64"
	"html/template"
	"net/http"
)

const accountPageJS = `
(function () {
    const button = document.getElementById("logout");
    const message = document.getElementById("message");

    if (!button) return;

    button.addEventListener("click", async function () {
        button.disabled = true;

        try {
            const response = await fetch("./logout", {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                redirect: "follow"
            });

            if (!response.ok) {
                throw new Error("Logout failed");
            }

            window.location.replace("./login");

        } catch (_) {
            message.textContent =
                "退出失败，请刷新页面后重试。";

            button.disabled = false;
        }
    });
})();
`

var accountPage = template.Must(
	template.New("account").Parse(`
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width,initial-scale=1">
<title>应用会话管理 - {{.Title}}</title>
<style>
* {box-sizing:border-box}
body {
    margin:0;
    padding:24px;
    background:#f4f6f9;
    color:#182230;
    font-family:system-ui,-apple-system,sans-serif;
}
.card {
    max-width:440px;
    margin:40px auto;
    padding:28px;
    background:#fff;
    border-radius:22px;
    box-shadow:0 8px 32px #1522380d;
}
h1 {
    font-size:24px;
    margin-bottom:6px;
}
.subtitle {
    color:#64748b;
    margin-bottom:24px;
}
.row {
    display:flex;
    justify-content:space-between;
    padding:14px 0;
    border-bottom:1px solid #e2e8f0;
    font-size:14px;
}
.ok {color:#16835e}
.warn {color:#b7791f}
.actions {
    margin-top:24px;
    display:grid;
    gap:12px;
}
.button {
    display:block;
    width:100%;
    border:1px solid #cbd5e1;
    border-radius:10px;
    padding:13px;
    background:transparent;
    color:inherit;
    text-align:center;
    text-decoration:none;
    font-size:15px;
    cursor:pointer;
}
.danger {
    border-color:#dc5656;
    color:#dc5656;
}
.button:disabled {
    opacity:.5;
    cursor:default;
}
.note {
    font-size:13px;
    color:#64748b;
    line-height:1.7;
    text-align:center;
    margin-top:20px;
}
#message {
    font-size:13px;
    color:#dc5656;
    text-align:center;
}
@media (prefers-color-scheme:dark) {
    body {background:#111827;color:#e5e7eb}
    .card {background:#1f2937}
    .row {border-color:#374151}
    .subtitle,.note {color:#9ca3af}
    .ok {color:#6ee7b7}
    .warn {color:#fbbf24}
}
</style>
</head>
<body>
<main class="card">

<h1>应用会话管理</h1>
<div class="subtitle">{{.Title}}</div>

<div class="row">
    <span>认证状态</span>
    {{if .Authenticated}}
    <strong class="ok">已登录</strong>
    {{else}}
    <strong class="warn">尚未登录</strong>
    {{end}}
</div>

<div class="row">
    <span>最大会话时间</span>
    <strong>8 小时</strong>
</div>

<div class="row">
    <span>空闲超时</span>
    <strong>30 分钟</strong>
</div>

<div class="actions">
{{if .Authenticated}}
    <a class="button" href="{{.Entry}}">
        返回应用
    </a>

    <button class="button danger"
        type="button" id="logout">
        退出应用登录
    </button>
{{else}}
    <a class="button" href="{{.Login}}">
        登录应用
    </a>
{{end}}
</div>

<p id="message" role="status"></p>

<div class="note">
    退出应用登录不会停止后台任务，
    也不会退出飞牛账号。
</div>

<div class="note">
    fnOS Gateway {{.Version}}
</div>

</main>
<script>` + accountPageJS + `</script>
</body>
</html>
`))

func renderAccountPage(
	w http.ResponseWriter,
	cfg Config,
	authenticated bool,
) {

	hash := sha256.Sum256(
		[]byte(accountPageJS),
	)

	digest := base64.StdEncoding.EncodeToString(
		hash[:],
	)

	authPageHeaders(w)

	w.Header().Set(
		"Content-Security-Policy",
		"default-src 'none'; "+
			"script-src 'sha256-"+digest+"'; "+
			"style-src 'unsafe-inline'; "+
			"connect-src 'self'; "+
			"frame-ancestors 'self'; "+
			"base-uri 'none'; "+
			"form-action 'none'",
	)

	w.Header().Set(
		"Content-Type",
		"text/html; charset=utf-8",
	)

	w.Header().Set(
		"Cache-Control",
		"no-store",
	)

	_ = accountPage.Execute(
		w,
		struct {
			Title         string
			Version       string
			Entry         string
			Login         string
			Authenticated bool
		}{
			Title:         cfg.Title,
			Version:       version,
			Entry:         cfg.Prefix + cfg.Entry,
			Login:         cfg.Prefix + "/_auth/login",
			Authenticated: authenticated,
		},
	)
}
