package catalog

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type DocumentRecord struct {
	ID        string `json:"id"`
	Tipo      string `json:"tipo"`
	Archivo   string `json:"archivo"`
	Secciones int    `json:"secciones"`
	Contenido string `json:"-"`
}

type PolicyChunk struct {
	ChunkID   string `json:"chunk_id"`
	DocID     string `json:"doc_id"`
	Archivo   string `json:"archivo"`
	Seccion   string `json:"seccion"`
	Fragmento string `json:"fragmento"`
}

// LoadDirectoryDocs parses catalogo.csv and all *.md policies in docsDir.
func LoadDirectoryDocs(docsDir string, maxChunkChars int) (CSVLoadResult, []DocumentRecord, []PolicyChunk, error) {
	csvPath := filepath.Join(docsDir, "catalogo.csv")
	csvRes, err := LoadCatalogCSV(csvPath)
	if err != nil {
		return CSVLoadResult{}, nil, nil, err
	}

	entries, err := os.ReadDir(docsDir)
	if err != nil {
		return CSVLoadResult{}, nil, nil, fmt.Errorf("no se pudo leer carpeta de documentos: %w", err)
	}

	var mdNames []string
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		if strings.EqualFold(filepath.Ext(e.Name()), ".md") {
			mdNames = append(mdNames, e.Name())
		}
	}
	sort.Strings(mdNames)

	docs := []DocumentRecord{
		{
			ID:        "catalogo_csv",
			Tipo:      "catalogo_csv",
			Archivo:   "catalogo.csv",
			Secciones: len(csvRes.Items),
			Contenido: csvRes.RawText,
		},
	}

	chunks := make([]PolicyChunk, 0)
	for _, name := range mdNames {
		fullPath := filepath.Join(docsDir, name)
		doc, docChunks, err := ParseMarkdownPolicy(fullPath, maxChunkChars)
		if err != nil {
			return CSVLoadResult{}, nil, nil, err
		}
		docs = append(docs, doc)
		chunks = append(chunks, docChunks...)
	}

	return csvRes, docs, chunks, nil
}

// ParseMarkdownPolicy splits a Markdown policy file by headings (#, ##, ###) within maxChunkChars.
func ParseMarkdownPolicy(mdPath string, maxChunkChars int) (DocumentRecord, []PolicyChunk, error) {
	rawBytes, err := os.ReadFile(mdPath)
	if err != nil {
		return DocumentRecord{}, nil, fmt.Errorf("no se pudo leer %s: %w", filepath.Base(mdPath), err)
	}
	rawBytes = bytes.TrimPrefix(rawBytes, []byte{0xEF, 0xBB, 0xBF})
	content := strings.ReplaceAll(string(rawBytes), "\r\n", "\n")

	archivo := filepath.Base(mdPath)
	stem := strings.TrimSuffix(archivo, filepath.Ext(archivo))
	docID := strings.NewReplacer(" ", "_", "-", "_").Replace(NormalizeText(stem))
	if docID == "" {
		docID = "politica_md"
	}

	lines := strings.Split(content, "\n")
	currentHeading := "# " + stem
	var bodyBuf strings.Builder
	type sectionBlock struct {
		heading string
		body    string
	}
	sections := make([]sectionBlock, 0)

	flush := func() {
		body := strings.TrimSpace(bodyBuf.String())
		bodyBuf.Reset()
		if body != "" {
			sections = append(sections, sectionBlock{heading: currentHeading, body: body})
		}
	}

	for _, line := range lines {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "# ") || strings.HasPrefix(trimmed, "## ") || strings.HasPrefix(trimmed, "### ") {
			flush()
			currentHeading = trimmed
			continue
		}
		bodyBuf.WriteString(line)
		bodyBuf.WriteByte('\n')
	}
	flush()

	chunks := make([]PolicyChunk, 0, len(sections))
	chunkIdx := 0
	for _, sec := range sections {
		for _, piece := range splitTextByLimit(sec.body, maxChunkChars) {
			chunkIdx++
			chunks = append(chunks, PolicyChunk{
				ChunkID:   fmt.Sprintf("%s#%d", docID, chunkIdx),
				DocID:     docID,
				Archivo:   archivo,
				Seccion:   sec.heading,
				Fragmento: piece,
			})
		}
	}

	doc := DocumentRecord{
		ID:        docID,
		Tipo:      "politica_md",
		Archivo:   archivo,
		Secciones: len(chunks),
		Contenido: strings.TrimSpace(content),
	}
	return doc, chunks, nil
}

func splitTextByLimit(text string, limit int) []string {
	clean := strings.TrimSpace(text)
	if clean == "" {
		return nil
	}
	if limit <= 0 || len([]rune(clean)) <= limit {
		return []string{clean}
	}

	paragraphs := strings.Split(clean, "\n\n")
	var out []string
	var cur strings.Builder

	flushCur := func() {
		if cur.Len() > 0 {
			out = append(out, strings.TrimSpace(cur.String()))
			cur.Reset()
		}
	}

	for _, p := range paragraphs {
		p = strings.TrimSpace(p)
		if p == "" {
			continue
		}
		if len([]rune(p)) > limit {
			flushCur()
			words := strings.Fields(p)
			for _, w := range words {
				if cur.Len() > 0 && len([]rune(cur.String()))+1+len([]rune(w)) > limit {
					flushCur()
				}
				if cur.Len() > 0 {
					cur.WriteByte(' ')
				}
				cur.WriteString(w)
			}
			flushCur()
			continue
		}
		if cur.Len() > 0 && len([]rune(cur.String()))+2+len([]rune(p)) > limit {
			flushCur()
		}
		if cur.Len() > 0 {
			cur.WriteString("\n\n")
		}
		cur.WriteString(p)
	}
	flushCur()
	return out
}
