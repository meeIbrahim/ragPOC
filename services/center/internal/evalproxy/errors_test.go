package evalproxy

import (
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"syscall"
	"testing"
)

// P5 (writer half): the exact bytes and headers the SPA parses.
func TestWriteDetail(t *testing.T) {
	for _, tc := range []struct {
		status int
		detail string
		want   string
	}{
		{http.StatusServiceUnavailable, detailUnavailable, `{"detail":"evaluation service unavailable"}`},
		{http.StatusServiceUnavailable, detailNotConfigured, `{"detail":"evaluation service not configured"}`},
		{http.StatusGatewayTimeout, detailTimedOut, `{"detail":"evaluation service timed out"}`},
	} {
		rec := httptest.NewRecorder()
		writeDetail(rec, tc.status, tc.detail)
		if rec.Code != tc.status {
			t.Errorf("status = %d; want %d", rec.Code, tc.status)
		}
		if got := rec.Body.String(); got != tc.want {
			t.Errorf("body = %s; want %s", got, tc.want)
		}
		if got := rec.Header().Get("Content-Type"); got != "application/json" {
			t.Errorf("Content-Type = %q", got)
		}
		if got := rec.Header().Get("Cache-Control"); got != "no-store" {
			t.Errorf("Cache-Control = %q", got)
		}
	}
}

// timeoutErr is a net.Error that says it timed out, like the transport's
// "timeout awaiting response headers" error.
type timeoutErr struct{}

func (timeoutErr) Error() string   { return "net/http: timeout awaiting response headers" }
func (timeoutErr) Timeout() bool   { return true }
func (timeoutErr) Temporary() bool { return true }

// tlsTimeoutErr mimics net/http's unexported TLS handshake timeout error.
type tlsTimeoutErr struct{}

func (tlsTimeoutErr) Error() string   { return "net/http: TLS handshake timeout" }
func (tlsTimeoutErr) Timeout() bool   { return true }
func (tlsTimeoutErr) Temporary() bool { return true }

// P8: connection-phase failures are 503 even when they time out; only the header wait is 504.
func TestClassify(t *testing.T) {
	refused := &net.OpError{Op: "dial", Net: "tcp", Err: os.NewSyscallError("connect", syscall.ECONNREFUSED)}
	tests := []struct {
		name       string
		err        error
		wantStatus int
		wantDetail string
		wantClass  string
	}{
		{"dial refused", refused, 503, detailUnavailable, classUnavailable},
		{"dial timeout", &net.OpError{Op: "dial", Net: "tcp", Err: timeoutErr{}}, 503, detailUnavailable, classUnavailable},
		{"wrapped dial", errors.Join(errors.New("proxy"), refused), 503, detailUnavailable, classUnavailable},
		{"dns not found", &net.OpError{Op: "dial", Net: "tcp", Err: &net.DNSError{Err: "no such host", Name: "analytics", IsNotFound: true}}, 503, detailUnavailable, classUnavailable},
		{"bare dns timeout", &net.DNSError{Err: "i/o timeout", Name: "analytics", IsTimeout: true}, 503, detailUnavailable, classUnavailable},
		{"header timeout", timeoutErr{}, 504, detailTimedOut, classTimeout},
		{"tls handshake timeout", tlsTimeoutErr{}, 503, detailUnavailable, classUnavailable},
		{"read reset after dial", &net.OpError{Op: "read", Net: "tcp", Err: syscall.ECONNRESET}, 503, detailUnavailable, classUnavailable},
		{"unexpected EOF", io.ErrUnexpectedEOF, 503, detailUnavailable, classUnavailable},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := classify(context.Background(), tc.err)
			if got.status != tc.wantStatus || got.detail != tc.wantDetail || got.class != tc.wantClass {
				t.Errorf("classify = %+v; want %d %q %q", got, tc.wantStatus, tc.wantDetail, tc.wantClass)
			}
		})
	}
}

// A3 first rule: once the client is gone, nothing is written, whatever the upstream error.
func TestClassifyClientGone(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	for _, err := range []error{timeoutErr{}, context.Canceled, &net.OpError{Op: "dial", Err: syscall.ECONNREFUSED}} {
		if got := classify(ctx, err); got.class != classClientGone || got.status != 0 {
			t.Errorf("classify(cancelled, %v) = %+v; want client gone", err, got)
		}
	}
}
