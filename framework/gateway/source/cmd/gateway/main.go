package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"html/template"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path"
	"regexp"
	"runtime"
	"strings"
	"syscall"
	"time"
)

const version = "0.5.0"

type Config struct {
	SetupPage    bool
	Debug        bool
	AuthMode     string
	PublicOrigin string
	AllowHTTP    bool
	Adapter      string
	Mode         string
	Upstream     string
	Entry        string
	Socket       string
	Prefix       string
	Title        string
}

type PageData struct {
	Title        string
	Version      string
	Architecture string
	Prefix       string
	Socket       string
}

var prefixPattern = regexp.MustCompile(
	`^/app/[a-zA-Z0-9][a-zA-Z0-9._-]*$`,
)

func validateConfig(cfg Config) error {
	if !prefixPattern.MatchString(cfg.Prefix) {
		return fmt.Errorf("invalid gateway prefix")
	}

	if !strings.HasPrefix(cfg.Socket, "/") {
		return fmt.Errorf("socket path must be absolute")
	}

	if len(cfg.Socket) > 103 {
		return fmt.Errorf("socket path is too long")
	}

	if strings.TrimSpace(cfg.Title) == "" {
		return fmt.Errorf("title must not be empty")
	}

	return nil
}

var page = template.Must(template.New("gateway").Parse(`
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width, initial-scale=1">
<title>{{.Title}}</title>
<style>
* { box-sizing:border-box; }
body {
    margin:0;
    padding:24px;
    background:#f4f6f9;
    color:#182230;
    font-family:system-ui,-apple-system,
    BlinkMacSystemFont,sans-serif;
}
.container {
    max-width:520px;
    margin:24px auto;
}
.card {
    background:white;
    padding:24px;
    border-radius:18px;
    box-shadow:0 4px 24px #00000008;
}
.success {
    width:72px;
    height:72px;
    border-radius:50%;
    margin:0 auto 20px;
    background:#e6f7ed;
    color:#18864b;
    font-size:44px;
    line-height:72px;
    text-align:center;
}
h1 {
    text-align:center;
    font-size:25px;
    margin:12px 0;
    color:#18864b;
}
.subtitle {
    color:#64748b;
    text-align:center;
    margin-bottom:28px;
}
.item {
    padding:13px 0;
    border-bottom:1px solid #e9edf2;
}
.label {
    font-size:12px;
    color:#64748b;
    margin-bottom:4px;
}
.value {
    font-size:15px;
    font-weight:600;
    overflow-wrap:anywhere;
}
.footer {
    padding:18px;
    text-align:center;
    font-size:12px;
    color:#64748b;
}
.status {
    background:#18864b;
    color:white;
    padding:14px;
    margin-top:22px;
    border-radius:10px;
    text-align:center;
}
</style>
</head>
<body>
<div class="container">
<div class="card">
    <div class="success">&#10003;</div>
    <h1>Gateway Connected</h1>
    <div class="subtitle">
        飞牛统一网关连接成功
    </div>
    <div class="item">
        <div class="label">Application</div>
        <div class="value">{{.Title}}</div>
    </div>
    <div class="item">
        <div class="label">Engine</div>
        <div class="value">Go Gateway</div>
    </div>
    <div class="item">
        <div class="label">Version</div>
        <div class="value">{{.Version}}</div>
    </div>
    <div class="item">
        <div class="label">Architecture</div>
        <div class="value">{{.Architecture}}</div>
    </div>
    <div class="item">
        <div class="label">Transport</div>
        <div class="value">Unix Domain Socket</div>
    </div>
    <div class="item">
        <div class="label">Gateway Prefix</div>
        <div class="value">{{.Prefix}}</div>
    </div>
    <div class="status">
        Gateway Test Passed
    </div>
</div>
<div class="footer">
    fnOS FPK Gateway Engine
</div>
</div>
</body>
</html>
`))

func newHandler(cfg Config) http.Handler {
	return http.HandlerFunc(
		func(w http.ResponseWriter, r *http.Request) {

			if r.URL.Path != cfg.Prefix &&
				!strings.HasPrefix(
					r.URL.Path,
					cfg.Prefix+"/",
				) {

				http.NotFound(w, r)
				return
			}

			if r.Method != http.MethodGet &&
				r.Method != http.MethodHead {

				w.Header().Set(
					"Allow",
					"GET, HEAD",
				)

				http.Error(
					w,
					"Method Not Allowed",
					http.StatusMethodNotAllowed,
				)

				return
			}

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
				"Content-Security-Policy",
				"default-src 'none'; "+
					"style-src 'unsafe-inline'; "+
					"frame-ancestors 'self'; "+
					"base-uri 'none'",
			)

			switch r.URL.Path {

			case cfg.Prefix:

				http.Redirect(
					w,
					r,
					cfg.Prefix+"/",
					http.StatusTemporaryRedirect,
				)

			case cfg.Prefix + "/health":

				w.Header().Set(
					"Content-Type",
					"application/json",
				)

				json.NewEncoder(w).Encode(
					map[string]interface{}{
						"status":       "ok",
						"version":      version,
						"architecture": runtime.GOARCH,
						"prefix":       cfg.Prefix,
					},
				)

			case cfg.Prefix + "/":

				w.Header().Set(
					"Content-Type",
					"text/html; charset=utf-8",
				)

				err := page.Execute(
					w,
					PageData{
						Title:        cfg.Title,
						Version:      version,
						Architecture: runtime.GOARCH,
						Prefix:       cfg.Prefix,
						Socket:       path.Base(cfg.Socket),
					},
				)

				if err != nil {
					log.Printf(
						"render error: %v",
						err,
					)
				}

			default:

				http.NotFound(w, r)

			}
		},
	)
}

func run(cfg Config) error {
	if err := validateConfig(cfg); err != nil {
		return err
	}

	if info, err := os.Lstat(cfg.Socket); err == nil {

		if info.Mode()&os.ModeSocket == 0 {
			return fmt.Errorf(
				"socket path exists and is not a socket",
			)
		}

		return fmt.Errorf(
			"socket already exists; " +
				"verify stale socket before removing it",
		)

	} else if !os.IsNotExist(err) {
		return err
	}

	handler, err := selectHandler(cfg)
	if err != nil {
		return err
	}

	if err := validateProxyConfig(cfg); err != nil {
		return err
	}

	handler, err = newAuthenticatedHandler(
		cfg,
		handler,
	)

	if err != nil {
		return err
	}

	syscall.Umask(0007)

	listener, err := net.Listen("unix", cfg.Socket)

	if err != nil {
		return err
	}

	defer listener.Close()

	if err := os.Chmod(cfg.Socket, 0660); err != nil {
		return err
	}

	server := &http.Server{
		Handler:           handler,
		ReadHeaderTimeout: 10 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      120 * time.Second,
		IdleTimeout:       30 * time.Second,
		MaxHeaderBytes:    32 * 1024,
	}

	ctx, stop := signal.NotifyContext(
		context.Background(),
		syscall.SIGTERM,
		syscall.SIGINT,
	)

	defer stop()

	errCh := make(chan error, 1)

	go func() {
		errCh <- server.Serve(listener)
	}()

	log.Printf("Gateway version: %s", version)
	log.Printf("Architecture: %s", runtime.GOARCH)
	log.Printf("Prefix: %s", cfg.Prefix)
	log.Printf("Socket: %s", cfg.Socket)
	log.Printf("Socket mode: 0660")
	log.Printf("Gateway mode: %s", cfg.Mode)
	log.Printf("Gateway adapter: %s", cfg.Adapter)
	log.Printf("Authentication mode: %s", cfg.AuthMode)

	if cfg.Mode == "proxy" {
		log.Printf("Upstream: %s", cfg.Upstream)
		log.Printf("Entry: %s", cfg.Entry)
	}

	log.Printf("Gateway ready")

	select {

	case err := <-errCh:

		if !errors.Is(err, http.ErrServerClosed) {
			return err
		}

	case <-ctx.Done():

		log.Printf("Stopping gateway")

		shutdownCtx, cancel := context.WithTimeout(
			context.Background(),
			5*time.Second,
		)

		defer cancel()

		if err := server.Shutdown(shutdownCtx); err != nil {
			server.Close()
			return err
		}
	}

	log.Printf("Gateway stopped")

	return nil
}

func main() {
	var cfg Config

	flag.BoolVar(
		&cfg.SetupPage,
		"setup-page",
		false,
		"serve configuration guidance instead of the application",
	)

	flag.BoolVar(
		&cfg.Debug,
		"debug",
		false,
		"enable diagnostic logging",
	)

	flag.StringVar(
		&cfg.AuthMode,
		"auth",
		"none",
		"authentication mode: none or basic-session",
	)

	flag.StringVar(
		&cfg.PublicOrigin,
		"public-origin",
		"",
		"comma-separated trusted external origins",
	)

	flag.BoolVar(
		&cfg.AllowHTTP,
		"allow-http",
		false,
		"permit insecure HTTP cookies for local testing only",
	)

	flag.StringVar(
		&cfg.Adapter,
		"adapter",
		"generic",
		"application adapter: generic or transmission",
	)

	flag.StringVar(
		&cfg.Mode,
		"mode",
		"test",
		"gateway mode: test or proxy",
	)

	flag.StringVar(
		&cfg.Upstream,
		"upstream",
		"",
		"loopback HTTP upstream",
	)

	flag.StringVar(
		&cfg.Entry,
		"entry",
		"/",
		"upstream entry path",
	)

	flag.StringVar(
		&cfg.Socket,
		"socket",
		"",
		"absolute Unix socket path",
	)

	flag.StringVar(
		&cfg.Prefix,
		"prefix",
		"/app/fnos-gateway-test",
		"fnOS gateway URL prefix",
	)

	flag.StringVar(
		&cfg.Title,
		"title",
		"FPK Gateway Test",
		"application display title",
	)

	showVersion := flag.Bool(
		"version",
		false,
		"show gateway version",
	)

	logFile := flag.String(
		"log-file",
		"",
		"absolute path of the rotating log file",
	)

	logMaxMiB := flag.Int(
		"log-max-mib",
		defaultLogMaxMiB,
		"maximum log file size in MiB",
	)

	logBackups := flag.Int(
		"log-backups",
		defaultLogBackups,
		"number of rotated log files",
	)

	flag.Parse()

	if *logMaxMiB < 1 || *logMaxMiB > 100 {
		log.Fatal("log-max-mib must be between 1 and 100")
	}

	if *logBackups < 1 || *logBackups > 10 {
		log.Fatal("log-backups must be between 1 and 10")
	}

	if *logFile != "" {

		writer, err := newRotatingLog(
			*logFile,
			int64(*logMaxMiB)*1024*1024,
			*logBackups,
		)

		if err != nil {
			log.Fatalf("unable to initialize rotating log: %v", err)
		}

		defer writer.Close()

		log.SetOutput(resilientLogWriter{
			primary:  writer,
			fallback: os.Stderr,
		})
	}

	setDebugLogging(cfg.Debug)

	if *showVersion {

		fmt.Printf(
			"fnos-fpk-gateway %s (%s/%s)\n",
			version,
			runtime.GOOS,
			runtime.GOARCH,
		)

		return
	}

	if err := run(cfg); err != nil {
		log.Fatal(err)
	}
}
