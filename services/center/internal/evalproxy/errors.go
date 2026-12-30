package evalproxy

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"strings"
)

// The SPA shows these, and the tests compare the literal JSON, so a change here fails a test.
const (
	detailUnavailable   = "evaluation service unavailable"
	detailNotConfigured = "evaluation service not configured"
	detailTimedOut      = "evaluation service timed out"
)

// Log classes for the one warn line per failed request.
const (
	classClientGone  = "client_gone"
	classUnavailable = "unavailable"
	classTimeout     = "timeout"
)

type outcome struct {
	status int // 0 = write nothing
	detail string
	class  string
}

// classify maps an upstream error to center's answer (spec A3), in order:
//  1. the client went away: write nothing;
//  2. a connection-phase failure (dial, including DNS and dial timeouts): 503;
//  3. the response-header timeout: 504;
//  4. anything else: 503.
//
// Order matters: a dial timeout is also a net.Error with Timeout(), but analytics never got
// the request, so it is "unavailable", not "timed out".
func classify(reqCtx context.Context, err error) outcome {
	if reqCtx.Err() != nil {
		return outcome{class: classClientGone}
	}
	var opErr *net.OpError
	var dnsErr *net.DNSError
	if (errors.As(err, &opErr) && opErr.Op == "dial") || errors.As(err, &dnsErr) {
		return outcome{status: http.StatusServiceUnavailable, detail: detailUnavailable, class: classUnavailable}
	}
	// The TLS handshake timeout is a connection-phase failure too (analytics never got the
	// request), but net/http keeps its type unexported: only its text identifies it.
	if strings.Contains(err.Error(), "TLS handshake timeout") {
		return outcome{status: http.StatusServiceUnavailable, detail: detailUnavailable, class: classUnavailable}
	}
	var netErr net.Error
	if errors.As(err, &netErr) && netErr.Timeout() {
		return outcome{status: http.StatusGatewayTimeout, detail: detailTimedOut, class: classTimeout}
	}
	return outcome{status: http.StatusServiceUnavailable, detail: detailUnavailable, class: classUnavailable}
}

// writeDetail writes center's own error in analytics' shape, {"detail": "..."} (spec D1).
func writeDetail(w http.ResponseWriter, status int, detail string) {
	body, _ := json.Marshal(struct {
		Detail string `json:"detail"`
	}{detail}) // a struct of one string cannot fail to marshal
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_, _ = w.Write(body)
}
