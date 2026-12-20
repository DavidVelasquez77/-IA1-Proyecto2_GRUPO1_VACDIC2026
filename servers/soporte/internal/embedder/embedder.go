package embedder

import (
	"context"
	"hash/fnv"
	"math"
	"strings"

	"github.com/DavidVelasquez77/robotin-soporte/internal/catalog"
)

const localHashDims = 2048

// Embedder defines deterministic or remote text vectorization for RAG.
type Embedder interface {
	Embed(ctx context.Context, text string) ([]float32, error)
	ModelName() string
}

// LocalHashEmbedder produces deterministic L2-normalized vectors in pure Go for tests/CI.
type LocalHashEmbedder struct {
	name string
}

func NewLocalHashEmbedder() *LocalHashEmbedder {
	return &LocalHashEmbedder{name: "local-hash-2048"}
}

func (e *LocalHashEmbedder) ModelName() string {
	return e.name
}

func (e *LocalHashEmbedder) Embed(_ context.Context, text string) ([]float32, error) {
	vec := make([]float32, localHashDims)
	tokens := catalog.Tokenize(text)
	if len(tokens) == 0 {
		vec[0] = 1
		return vec, nil
	}

	seen := make(map[string]struct{}, len(tokens)*3)
	addFeature := func(feature string, weight float64) {
		if _, exists := seen[feature]; exists {
			return
		}
		seen[feature] = struct{}{}
		h := fnv.New32a()
		_, _ = h.Write([]byte(feature))
		idx := int(h.Sum32() % localHashDims)
		vec[idx] += float32(weight)
	}

	for _, tok := range tokens {
		if isSpanishStopWord(tok) {
			continue
		}
		stem := spanishStem(tok)
		addFeature("stem:"+stem, 2.5)
		addFeature("w:"+tok, 1.2)
		runes := []rune(tok)
		if len(runes) >= 4 {
			addFeature("p4:"+string(runes[:4]), 1.0)
		}
	}

	var normSq float64
	for _, v := range vec {
		normSq += float64(v) * float64(v)
	}
	if normSq == 0 {
		for _, tok := range tokens {
			addFeature("sw:"+strings.ToLower(tok), 1.0)
		}
		for _, v := range vec {
			normSq += float64(v) * float64(v)
		}
	}
	if normSq > 0 {
		invNorm := float32(1.0 / math.Sqrt(normSq))
		for i := range vec {
			vec[i] *= invNorm
		}
	}
	return vec, nil
}

func spanishStem(tok string) string {
	for _, suf := range []string{"ciones", "cion", "amientos", "amiento", "idades", "idad", "antes", "ante", "ables", "able", "mente", "es", "s"} {
		if strings.HasSuffix(tok, suf) && len([]rune(tok))-len([]rune(suf)) >= 4 {
			return strings.TrimSuffix(tok, suf)
		}
	}
	runes := []rune(tok)
	if len(runes) > 5 && (runes[len(runes)-1] == 'a' || runes[len(runes)-1] == 'o' || runes[len(runes)-1] == 'e') {
		return string(runes[:len(runes)-1])
	}
	return tok
}

func isSpanishStopWord(tok string) bool {
	switch tok {
	case "de", "la", "el", "los", "las", "un", "una", "unos", "unas",
		"en", "por", "para", "con", "sin", "que", "cual", "como", "es",
		"son", "y", "o", "a", "al", "del", "se", "su", "sus", "me", "mi",
		"cuesta", "vale", "precio", "aproximado", "dame", "verdad", "dentro",
		"primeros", "aplica", "aplican", "presentando", "sobre", "toda", "todo",
		"posteriores", "original":
		return true
	default:
		return false
	}
}
