package main

import (
	"html/template"
	"net/http"
)

var setupPage = template.Must(
	template.New("setup").Parse(`
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width,initial-scale=1">
<title>{{.Title}}</title>
<style>
* {box-sizing:border-box}
body {
    margin:0;
    padding:24px;
    background:#f4f6f9;
    color:#182230;
    font-family:system-ui,-apple-system,sans-serif;
}
.container {
    max-width:440px;
    margin:40px auto;
}
.card {
    padding:28px;
    border-radius:22px;
    background:#ffffff;
    box-shadow:0 8px 32px #1522380d;
}
.logo {
    width:72px;
    height:72px;
    margin:0 auto 24px;
    border-radius:20px;
    background:#e8f1ff;
    color:#2874d5;
    text-align:center;
    line-height:72px;
    font-size:36px;
}
h1 {
    font-size:25px;
    text-align:center;
}
.subtitle {
    text-align:center;
    color:#64748b;
    margin-bottom:24px;
}
.status {
    border-radius:12px;
    padding:16px;
    background:#f4f6f9;
    font-size:14px;
    line-height:2;
}
.ok {color:#16835e}
.warn {color:#b7791f}
.help {
    font-size:14px;
    line-height:1.8;
    margin-top:24px;
}
.footer {
    text-align:center;
    padding:24px;
    color:#94a3b8;
    font-size:12px;
}
@media (prefers-color-scheme:dark) {
    body {background:#111827;color:#e5e7eb}
    .card {background:#1f2937}
    .status {background:#111827}
    .subtitle {color:#9ca3af}
    .ok {color:#6ee7b7}
    .warn {color:#fbbf24}
}
</style>
</head>
<body>
<div class="container">
<div class="card">
    <div class="logo">&#9881;</div>
    <h1>网关尚未配置</h1>
    <div class="subtitle">{{.Title}}</div>

    <div class="status">
        <div class="ok">✓ Gateway 服务已启动</div>
        <div class="ok">✓ 应用入口连接正常</div>
        <div class="warn">! 网关未启用或配置无效</div>
    </div>

    <div class="help">
        请联系应用管理员完成可信访问地址配置。
        <p>当前仅提供配置引导，应用代理及认证接口均未启用。</p>
    </div>
</div>
<div class="footer">
    fnOS Gateway {{.Version}} · Setup Mode
</div>
</div>
</body>
</html>
`))

func newSetupHandler(cfg Config) http.Handler {
	return http.HandlerFunc(
		func(w http.ResponseWriter, r *http.Request) {

			p := r.URL.Path

			if r.Method != http.MethodGet &&
				r.Method != http.MethodHead {

				w.Header().Set("Allow", "GET, HEAD")
				http.Error(w, "Method Not Allowed", 405)
				return
			}

			if p == cfg.Prefix+"/health" {
				w.Header().Set(
					"Content-Type",
					"application/json",
				)
				w.Header().Set(
					"Cache-Control",
					"no-store",
				)
				w.Write([]byte(
					`{"status":"ok","mode":"setup"}`,
				))
				return
			}

			if p != cfg.Prefix &&
				p != cfg.Prefix+"/" {

				http.NotFound(w, r)
				return
			}

			authPageHeaders(w)

			w.Header().Set(
				"Content-Type",
				"text/html; charset=utf-8",
			)

			if r.Method == http.MethodHead {
				return
			}

			_ = setupPage.Execute(
				w,
				struct {
					Title   string
					Version string
				}{
					Title:   cfg.Title,
					Version: version,
				},
			)
		},
	)
}
