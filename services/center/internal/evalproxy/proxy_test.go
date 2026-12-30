package evalproxy_test

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"net/http/httputil"
	"strings"
	"sync"
	"testing"
	"time"

	"center-service/internal/config"
	"center-service/internal/evalproxy"
)

// logBuf is a slog sink the handler and the test can use from different goroutines.
type logBuf struct {
	mu  sync.Mutex
	buf bytes.Buffer
}

func (b *logBuf) Write(p []byte) (int, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.Write(p)
}

func (b *logBuf) String() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.buf.String()
}

func newLogger() (*slog.Logger, *logBuf) {
	b := &logBuf{}
	return slog.New(slog.NewTextHandler(b, &slog.HandlerOptions{Level: slog.LevelDebug})), b
}

// seen is what the fake analytics received.
type seen struct {
	method, path, rawPath, rawQuery, host string
	header                                http.Header
	body                                  string
}

// fakeAnalytics records each request and answers with status, a JSON content type and body.
func fakeAnalytics(t *testing.T, status int, body string) (*httptest.Server, chan seen) {
	t.Helper()
	got := make(chan seen, 10)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		got <- seen{r.Method, r.URL.Path, r.URL.RawPath, r.URL.RawQuery, r.Host, r.Header.Clone(), string(b)}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("X-Upstream", "analytics")
		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}))
	t.Cleanup(srv.Close)
	return srv, got
}

func newProxy(t *testing.T, url string, timeout time.Duration) (http.Handler, *logBuf) {
	t.Helper()
	logger, logs := newLogger()
	h, err := evalproxy.New(config.AnalyticsConfig{URL: url, Timeout: config.Duration(timeout)}, logger)
	if err != nil {
		t.Fatal(err)
	}
	return h, logs
}

func serve(h http.Handler, method, target, body string) *httptest.ResponseRecorder {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(method, target, strings.NewReader(body))
	if body != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	h.ServeHTTP(rec, req)
	return rec
}

func receive(t *testing.T, got chan seen) seen {
	t.Helper()
	select {
	case s := <-got:
		return s
	case <-time.After(5 * time.Second):
		t.Fatal("upstream got no request")
		return seen{}
	}
}

func wantDetail(t *testing.T, rec *httptest.ResponseRecorder, status int, body string) {
	t.Helper()
	if rec.Code != status || rec.Body.String() != body {
		t.Fatalf("got %d %s; want %d %s", rec.Code, rec.Body.String(), status, body)
	}
	if ct := rec.Header().Get("Content-Type"); ct != "application/json" {
		t.Errorf("Content-Type = %q", ct)
	}
	if cc := rec.Header().Get("Cache-Control"); cc != "no-store" {
		t.Errorf("Cache-Control = %q", cc)
	}
}

func warnCount(logs *logBuf) int { return strings.Count(logs.String(), "level=WARN") }

// closedAddr returns a loopback address nothing listens on (a listener opened, then closed).
func closedAddr(t *testing.T) string {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := ln.Addr().String()
	_ = ln.Close()
	return addr
}

// P1: the prefix is stripped, and analytics' status, headers and body come back byte for byte.
func TestForwardsGet(t *testing.T) {
	up, got := fakeAnalytics(t, http.StatusOK, `{"recipes":[]}`)
	h, _ := newProxy(t, up.URL, 5*time.Second)
	rec := serve(h, http.MethodGet, "/eval/recipes", "")
	s := receive(t, got)
	if s.method != http.MethodGet || s.path != "/recipes" {
		t.Errorf("upstream got %s %s; want GET /recipes", s.method, s.path)
	}
	if want := strings.TrimPrefix(up.URL, "http://"); s.host != want {
		t.Errorf("upstream Host = %q; want %q", s.host, want)
	}
	if rec.Code != http.StatusOK || rec.Body.String() != `{"recipes":[]}` {
		t.Errorf("got %d %q", rec.Code, rec.Body.String())
	}
	if rec.Header().Get("Content-Type") != "application/json" || rec.Header().Get("X-Upstream") != "analytics" {
		t.Errorf("headers = %v", rec.Header())
	}
}

// P2: method, content type and body reach analytics; its 202 comes back.
func TestForwardsPostBody(t *testing.T) {
	up, got := fakeAnalytics(t, http.StatusAccepted, `{"id":9,"status":"PENDING"}`)
	h, _ := newProxy(t, up.URL, 5*time.Second)
	rec := serve(h, http.MethodPost, "/eval/runs", `{"recipe":"recipe-a"}`)
	s := receive(t, got)
	if s.method != http.MethodPost || s.path != "/runs" || s.body != `{"recipe":"recipe-a"}` {
		t.Errorf("upstream got %s %s %q", s.method, s.path, s.body)
	}
	if ct := s.header.Get("Content-Type"); ct != "application/json" {
		t.Errorf("upstream Content-Type = %q", ct)
	}
	if rec.Code != http.StatusAccepted || rec.Body.String() != `{"id":9,"status":"PENDING"}` {
		t.Errorf("got %d %q", rec.Code, rec.Body.String())
	}
}

// P3: the query is passed as is.
func TestForwardsQuery(t *testing.T) {
	up, got := fakeAnalytics(t, http.StatusOK, `{}`)
	h, _ := newProxy(t, up.URL, 5*time.Second)
	serve(h, http.MethodGet, "/eval/compare?a=7&b=8", "")
	if s := receive(t, got); s.path != "/compare" || s.rawQuery != "a=7&b=8" {
		t.Errorf("upstream got %s ? %s", s.path, s.rawQuery)
	}
}

// P4: analytics' own errors pass through unchanged, and none of them is logged as a proxy error.
func TestPassesUpstreamErrorsThrough(t *testing.T) {
	for _, status := range []int{404, 405, 409, 422, 500, 503} {
		up, got := fakeAnalytics(t, status, `{"detail":"from analytics"}`)
		h, logs := newProxy(t, up.URL, 5*time.Second)
		rec := serve(h, http.MethodDelete, "/eval/runs/7", "")
		receive(t, got)
		if rec.Code != status || rec.Body.String() != `{"detail":"from analytics"}` {
			t.Errorf("upstream %d: got %d %q", status, rec.Code, rec.Body.String())
		}
		if rec.Header().Get("Cache-Control") != "" {
			t.Errorf("upstream %d: center added Cache-Control to analytics' response", status)
		}
		if n := warnCount(logs); n != 0 {
			t.Errorf("upstream %d: %d warn lines", status, n)
		}
	}
}

// P5: nothing listening is a 503 in analytics' error shape, logged once.
func TestUnreachableIs503(t *testing.T) {
	h, logs := newProxy(t, "http://"+closedAddr(t), 5*time.Second)
	rec := serve(h, http.MethodGet, "/eval/recipes", "")
	wantDetail(t, rec, http.StatusServiceUnavailable, `{"detail":"evaluation service unavailable"}`)
	if n := warnCount(logs); n != 1 || !strings.Contains(logs.String(), "class=unavailable") {
		t.Errorf("logs (%d warn) = %s", n, logs)
	}
}

// P6: an empty url is "not configured": no reverse proxy is built, so nothing can dial.
func TestNotConfigured(t *testing.T) {
	h, _ := newProxy(t, "", 0)
	if _, ok := h.(*httputil.ReverseProxy); ok {
		t.Fatal("empty url built a reverse proxy")
	}
	for _, m := range []string{http.MethodGet, http.MethodPost} {
		rec := serve(h, m, "/eval/recipes", "")
		wantDetail(t, rec, http.StatusServiceUnavailable, `{"detail":"evaluation service not configured"}`)
	}
}

// P7: no response headers within the timeout is a 504, logged once.
func TestSlowHeadersIs504(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-r.Context().Done():
		case <-time.After(5 * time.Second):
		}
	}))
	t.Cleanup(up.Close)
	h, logs := newProxy(t, up.URL, 50*time.Millisecond)
	start := time.Now()
	rec := serve(h, http.MethodGet, "/eval/recipes", "")
	if d := time.Since(start); d > 2*time.Second {
		t.Errorf("took %v; the 50ms timeout should end it", d)
	}
	wantDetail(t, rec, http.StatusGatewayTimeout, `{"detail":"evaluation service timed out"}`)
	if n := warnCount(logs); n != 1 || !strings.Contains(logs.String(), "class=timeout") {
		t.Errorf("logs (%d warn) = %s", n, logs)
	}
}

// statusSpy records whether anything was written.
type statusSpy struct {
	header http.Header
	status int
	body   bytes.Buffer
}

func (s *statusSpy) Header() http.Header         { return s.header }
func (s *statusSpy) Write(p []byte) (int, error) { return s.body.Write(p) }
func (s *statusSpy) WriteHeader(code int)        { s.status = code }

// P9: a client that leaves while analytics is thinking gets nothing written, analytics' request
// is cancelled, and it is not a warning (SPA polls get cancelled all the time).
func TestClientCancel(t *testing.T) {
	arrived := make(chan struct{})
	upstreamCancelled := make(chan struct{})
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		close(arrived)
		select {
		case <-r.Context().Done():
			close(upstreamCancelled)
		case <-time.After(5 * time.Second):
		}
	}))
	t.Cleanup(up.Close)
	h, logs := newProxy(t, up.URL, 5*time.Second)

	ctx, cancel := context.WithCancel(context.Background())
	req := httptest.NewRequest(http.MethodGet, "/eval/runs/7", nil).WithContext(ctx)
	spy := &statusSpy{header: http.Header{}}
	done := make(chan struct{})
	go func() {
		defer close(done)
		h.ServeHTTP(spy, req)
	}()
	<-arrived
	cancel()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("handler did not return after the client left")
	}
	select {
	case <-upstreamCancelled:
	case <-time.After(5 * time.Second):
		t.Fatal("upstream request was not cancelled")
	}
	if spy.status != 0 || spy.body.Len() != 0 {
		t.Errorf("wrote %d %q after the client left", spy.status, spy.body.String())
	}
	if n := warnCount(logs); n != 0 {
		t.Errorf("%d warn lines: %s", n, logs)
	}
	if !strings.Contains(logs.String(), "level=DEBUG") {
		t.Errorf("client gone not logged at debug: %s", logs)
	}
}

// P10: one handler recovers when analytics comes up, with no restart.
func TestRecoversWithoutRestart(t *testing.T) {
	addr := closedAddr(t)
	h, _ := newProxy(t, "http://"+addr, 5*time.Second)
	if rec := serve(h, http.MethodGet, "/eval/healthz", ""); rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("down: got %d; want 503", rec.Code)
	}

	var ln net.Listener
	var err error
	for range 3 { // the port was free a moment ago; retry in case the OS is slow to release it
		if ln, err = net.Listen("tcp", addr); err == nil {
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	if err != nil {
		t.Skipf("could not re-listen on %s: %v", addr, err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = io.WriteString(w, `{"status":"ok"}`)
	})}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })

	if rec := serve(h, http.MethodGet, "/eval/healthz", ""); rec.Code != http.StatusOK || rec.Body.String() != `{"status":"ok"}` {
		t.Fatalf("up: got %d %q; want 200", rec.Code, rec.Body.String())
	}
}

// P11: only the /eval prefix goes; nested and encoded segments survive.
func TestPrefixStrip(t *testing.T) {
	up, got := fakeAnalytics(t, http.StatusOK, `{}`)
	h, _ := newProxy(t, up.URL+"/", 5*time.Second) // a trailing "/" on the url must not double up
	serve(h, http.MethodGet, "/eval/runs/7/questions", "")
	if s := receive(t, got); s.path != "/runs/7/questions" {
		t.Errorf("path = %q", s.path)
	}
	serve(h, http.MethodGet, "/eval/runs/7%2F8", "")
	if s := receive(t, got); s.rawPath != "/runs/7%2F8" {
		t.Errorf("raw path = %q (path %q); want /runs/7%%2F8", s.rawPath, s.path)
	}
}

// P12: analytics can see who asked.
func TestSetsForwardedHeaders(t *testing.T) {
	up, got := fakeAnalytics(t, http.StatusOK, `{}`)
	h, _ := newProxy(t, up.URL, 5*time.Second)
	serve(h, http.MethodGet, "/eval/recipes", "") // httptest.NewRequest: RemoteAddr 192.0.2.1, Host example.com
	s := receive(t, got)
	for k, want := range map[string]string{
		"X-Forwarded-For":   "192.0.2.1",
		"X-Forwarded-Proto": "http",
		"X-Forwarded-Host":  "example.com",
	} {
		if v := s.header.Get(k); v != want {
			t.Errorf("%s = %q; want %q", k, v, want)
		}
	}
}
