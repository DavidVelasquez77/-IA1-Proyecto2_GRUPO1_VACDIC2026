package embedder

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// OllamaEmbedder calls Ollama /api/embed with automatic fallback to /api/embeddings.
type OllamaEmbedder struct {
	baseURL string
	model   string
	client  *http.Client
}

func NewOllamaEmbedder(baseURL, model string, timeout time.Duration) *OllamaEmbedder {
	if timeout <= 0 {
		timeout = 15 * time.Second
	}
	return &OllamaEmbedder{
		baseURL: strings.TrimRight(strings.TrimSpace(baseURL), "/"),
		model:   strings.TrimSpace(model),
		client:  &http.Client{Timeout: timeout},
	}
}

func (o *OllamaEmbedder) ModelName() string {
	return o.model
}

func (o *OllamaEmbedder) Embed(ctx context.Context, text string) ([]float32, error) {
	vec, fallback, err := o.callEmbedEndpoint(ctx, text)
	if err == nil {
		return vec, nil
	}
	if !fallback {
		return nil, err
	}
	return o.callLegacyEmbeddingsEndpoint(ctx, text)
}

func (o *OllamaEmbedder) callEmbedEndpoint(ctx context.Context, text string) ([]float32, bool, error) {
	payload := map[string]any{
		"model": o.model,
		"input": text,
	}
	body, _ := json.Marshal(payload)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, o.baseURL+"/api/embed", bytes.NewReader(body))
	if err != nil {
		return nil, false, errors.New("no se pudo construir la petición al servicio de embeddings")
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := o.client.Do(req)
	if err != nil {
		return nil, false, errors.New("servicio de embeddings Ollama no disponible o excedió el timeout")
	}
	defer resp.Body.Close()

	respBytes, _ := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if resp.StatusCode == http.StatusNotFound || resp.StatusCode == http.StatusMethodNotAllowed {
		return nil, true, errors.New("endpoint /api/embed no disponible, intentando /api/embeddings")
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, false, fmt.Errorf("error del servicio de embeddings (HTTP %d)", resp.StatusCode)
	}

	var parsed struct {
		Embeddings [][]float32 `json:"embeddings"`
	}
	if err := json.Unmarshal(respBytes, &parsed); err != nil || len(parsed.Embeddings) == 0 || len(parsed.Embeddings[0]) == 0 {
		return nil, false, errors.New("respuesta inválida desde /api/embed")
	}
	return parsed.Embeddings[0], false, nil
}

func (o *OllamaEmbedder) callLegacyEmbeddingsEndpoint(ctx context.Context, text string) ([]float32, error) {
	payload := map[string]any{
		"model":  o.model,
		"prompt": text,
	}
	body, _ := json.Marshal(payload)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, o.baseURL+"/api/embeddings", bytes.NewReader(body))
	if err != nil {
		return nil, errors.New("no se pudo construir la petición al servicio de embeddings")
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := o.client.Do(req)
	if err != nil {
		return nil, errors.New("servicio de embeddings Ollama no disponible o excedió el timeout")
	}
	defer resp.Body.Close()

	respBytes, _ := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("error del servicio de embeddings (HTTP %d)", resp.StatusCode)
	}

	var parsed struct {
		Embedding []float32 `json:"embedding"`
	}
	if err := json.Unmarshal(respBytes, &parsed); err != nil || len(parsed.Embedding) == 0 {
		return nil, errors.New("respuesta inválida desde /api/embeddings")
	}
	return parsed.Embedding, nil
}
