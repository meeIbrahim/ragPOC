//go:build e2e

package e2e

import (
	"io"
	"net/http"
	"testing"
)

// eval-proxy E1 (PRD section 10, "Analytics service down"): the e2e stack points
// [go.analytics].url at http://analytics:8090 but never starts analytics, so /eval/* is a 503 in
// analytics' error shape while the rest of the app keeps answering.
func testEvalProxyDown(t *testing.T) {
	resp, err := httpClient.Get(centerURL() + "/eval/recipes")
	if err != nil {
		t.Fatalf("GET /eval/recipes: %v", err)
	}
	body, err := io.ReadAll(resp.Body)
	resp.Body.Close()
	if err != nil {
		t.Fatalf("read /eval/recipes body: %v", err)
	}
	if resp.StatusCode != http.StatusServiceUnavailable {
		t.Fatalf("GET /eval/recipes = %d %s; want 503 with analytics down", resp.StatusCode, body)
	}
	if got, want := string(body), `{"detail":"evaluation service unavailable"}`; got != want {
		t.Errorf("body = %s; want %s", got, want)
	}
	if ct := resp.Header.Get("Content-Type"); ct != "application/json" {
		t.Errorf("Content-Type = %q; want application/json", ct)
	}

	docs, err := httpClient.Get(centerURL() + "/documents")
	if err != nil {
		t.Fatalf("GET /documents: %v", err)
	}
	_, _ = io.Copy(io.Discard, docs.Body)
	docs.Body.Close()
	if docs.StatusCode != http.StatusOK {
		t.Errorf("GET /documents = %d; want 200: analytics being down must not affect the rest", docs.StatusCode)
	}
}
