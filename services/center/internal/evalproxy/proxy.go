// Package evalproxy serves center's /eval/* routes: a reverse proxy to the analytics API, so the
// browser reaches it on center's own origin (PRD S12). When analytics is down or slow, /eval/*
// answers 503 or 504 in analytics' error shape, and every other route is unaffected.
package evalproxy

import (
	"errors"
	"log/slog"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strings"

	"center-service/internal/config"
)

// prefix is where the router mounts this handler; analytics' own paths have no prefix.
const prefix = "/eval"

// New builds the /eval/ handler from [go.analytics]. An empty URL gives a handler that only
// answers 503 "not configured" and never dials. Each request dials fresh (no retries, no cached
// "down" flag), so analytics can stop and start without a center restart.
func New(cfg config.AnalyticsConfig, logger *slog.Logger) (http.Handler, error) {
	if cfg.URL == "" {
		return http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			writeDetail(w, http.StatusServiceUnavailable, detailNotConfigured)
		}), nil
	}
	target, err := url.Parse(cfg.URL)
	if err != nil {
		// Config.Validate already rejects this; reached only by a caller that skipped it.
		return nil, errors.New("go.analytics.url is not a valid URL")
	}

	base, ok := http.DefaultTransport.(*http.Transport)
	if !ok {
		return nil, errors.New("http.DefaultTransport is not an *http.Transport")
	}
	transport := base.Clone()
	// Only the wait for response headers is bounded: a big /questions body may stream for longer.
	transport.ResponseHeaderTimeout = cfg.Timeout.Std()

	return &httputil.ReverseProxy{
		Rewrite: func(pr *httputil.ProxyRequest) {
			// Strip before SetURL, which joins the target path with the outbound path. RawPath
			// too, so an encoded segment such as 7%2F8 reaches analytics still encoded.
			pr.Out.URL.Path = strings.TrimPrefix(pr.Out.URL.Path, prefix)
			pr.Out.URL.RawPath = strings.TrimPrefix(pr.Out.URL.RawPath, prefix)
			pr.SetURL(target)
			pr.SetXForwarded()
		},
		Transport: transport,
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			o := classify(r.Context(), err)
			if o.status == 0 {
				// SPA polls are cancelled on every tab switch: not worth a warning.
				logger.Debug("eval proxy: client gone", "method", r.Method, "path", r.URL.Path, "err", err)
				return
			}
			logger.Warn("eval proxy", "method", r.Method, "path", r.URL.Path, "class", o.class, "err", err)
			writeDetail(w, o.status, o.detail)
		},
		// Errors after the headers are sent (a body cut off mid-stream) only reach this log.
		ErrorLog: slog.NewLogLogger(logger.Handler(), slog.LevelWarn),
	}, nil
}
