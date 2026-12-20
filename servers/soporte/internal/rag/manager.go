package rag

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/DavidVelasquez77/robotin-soporte/internal/catalog"
	"github.com/DavidVelasquez77/robotin-soporte/internal/embedder"
	"github.com/philippgille/chromem-go"
)

const (
	collectionProductos = "productos"
	collectionPoliticas = "politicas"
	stateFileName       = "index_state.json"
	snapshotFileName    = "catalog_snapshot.json"
)

type IndexState struct {
	UltimaIndexacion       string  `json:"ultima_indexacion"`
	TotalDocumentos        int     `json:"total_documentos"`
	TotalFragmentos        int     `json:"total_fragmentos"`
	FilasCatalogoValidas   int     `json:"filas_catalogo_validas"`
	FilasCatalogoDescartadas int   `json:"filas_catalogo_descartadas"`
	ModeloEmbeddings       string  `json:"modelo_embeddings"`
	EstrategiaFragmentacion string `json:"estrategia_fragmentacion"`
	TamanoFragmento        int     `json:"tamano_fragmento"`
	UmbralSimilitud        float64 `json:"umbral_similitud"`
	RutaActiva             string  `json:"ruta_activa"`
}

type FuenteCatalogo struct {
	Tipo             string `json:"tipo"`
	Archivo          string `json:"archivo"`
	Fila             int    `json:"fila"`
	TextoReferencia  string `json:"texto_referencia"`
}

type FuentePolitica struct {
	Tipo      string `json:"tipo"`
	Archivo   string `json:"archivo"`
	Seccion   string `json:"seccion"`
	Fragmento string `json:"fragmento"`
}

type ProductoMatch struct {
	Producto         string         `json:"producto"`
	Presentacion     string         `json:"presentacion"`
	Categoria        string         `json:"categoria"`
	Laboratorio      string         `json:"laboratorio"`
	PrecioQ          float64        `json:"precio_q"`
	RequiereReceta   bool           `json:"requiere_receta"`
	PuntajeSimilitud float64        `json:"puntaje_similitud"`
	Fuente           FuenteCatalogo `json:"fuente"`
}

type BuscarProductoOutput struct {
	Encontrado bool            `json:"encontrado"`
	Resultados []ProductoMatch `json:"resultados"`
	Mensaje    string          `json:"mensaje,omitempty"`
}

type OpcionPresentacion struct {
	Presentacion     string         `json:"presentacion"`
	PrecioQ          float64        `json:"precio_q"`
	PrecioFormateado string         `json:"precio_formateado"`
	RequiereReceta   bool           `json:"requiere_receta"`
	Fuente           FuenteCatalogo `json:"fuente"`
}

type ConsultarPrecioOutput struct {
	Encontrado        bool                 `json:"encontrado"`
	RequierePrecision bool                 `json:"requiere_precision"`
	Motivo            string               `json:"motivo,omitempty"`
	Producto          string               `json:"producto"`
	Presentacion      *string              `json:"presentacion"`
	PrecioQ           *float64             `json:"precio_q"`
	PrecioFormateado  *string              `json:"precio_formateado"`
	RequiereReceta    *bool                `json:"requiere_receta,omitempty"`
	Fuente            *FuenteCatalogo      `json:"fuente"`
	Opciones          []OpcionPresentacion `json:"opciones,omitempty"`
	Mensaje           string               `json:"mensaje,omitempty"`
}

type ConsultarPoliticaOutput struct {
	Encontrado bool             `json:"encontrado"`
	Respuesta  string           `json:"respuesta"`
	Fuente     *FuentePolitica  `json:"fuente,omitempty"`
	Citas      []FuentePolitica `json:"citas"`
}

type ReindexarOutput struct {
	Estado                     string `json:"estado"`
	RutaAutorizada             string `json:"ruta_autorizada"`
	DocumentosIndexados        int    `json:"documentos_indexados"`
	FragmentosIndexados        int    `json:"fragmentos_indexados"`
	FilasCatalogoValidas       int    `json:"filas_catalogo_validas"`
	FilasCatalogoDescartadas   int    `json:"filas_catalogo_descartadas"`
	IndiceAnteriorPreservado   bool   `json:"indice_anterior_preservado_en_fallo"`
}

type persistedSnapshot struct {
	Items     []catalog.CatalogItem    `json:"items"`
	Discarded []catalog.DiscardedRow   `json:"discarded"`
	Docs      []catalog.DocumentRecord `json:"docs"`
	DocsText  map[string]string        `json:"docs_text"`
}

type Manager struct {
	mu           sync.RWMutex
	docsDir      string
	allowedRoot  string
	indexDir     string
	embedder     embedder.Embedder
	threshold    float64
	maxChunk     int
	db           *chromem.DB
	prodCol      *chromem.Collection
	polCol       *chromem.Collection
	snapshot     persistedSnapshot
	state        IndexState
}

// ValidateAuthorizedPath resolves requested path canonically inside allowedRoot without path traversal.
func ValidateAuthorizedPath(requested, defaultDocsDir, allowedRoot string) (string, error) {
	rootRaw := strings.TrimSpace(allowedRoot)
	if rootRaw == "" {
		rootRaw = defaultDocsDir
	}
	absRoot, err := filepath.Abs(rootRaw)
	if err != nil {
		return "", errors.New("directorio raíz autorizado inválido")
	}
	realRoot, err := filepath.EvalSymlinks(absRoot)
	if err != nil {
		return "", fmt.Errorf("el directorio raíz autorizado no existe: %w", err)
	}

	raw := strings.TrimSpace(requested)
	var candidate string
	if raw == "" {
		candidate, err = filepath.Abs(defaultDocsDir)
		if err != nil {
			return "", errors.New("SOPORTE_DOCS_DIR inválido")
		}
	} else {
		// Reject explicit parent traversal before resolution.
		cleanedSlashes := strings.ReplaceAll(raw, "\\", "/")
		for _, seg := range strings.Split(cleanedSlashes, "/") {
			if seg == ".." {
				return "", errors.New("ruta rechazada: no se permiten segmentos '..' fuera del directorio autorizado")
			}
		}
		if filepath.IsAbs(raw) {
			candidate = filepath.Clean(raw)
		} else {
			absCandidate := filepath.Clean(filepath.Join(realRoot, raw))
			if _, statErr := os.Stat(absCandidate); statErr == nil {
				candidate = absCandidate
			} else {
				// Allow passing basename matching allowedRoot itself (e.g., "soporte_documentos_demo").
				if filepath.Base(realRoot) == filepath.Clean(raw) {
					candidate = realRoot
				} else {
					candidate = absCandidate
				}
			}
		}
	}

	realTarget, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		return "", fmt.Errorf("la carpeta solicitada no existe o es inaccesible: %w", err)
	}
	info, err := os.Stat(realTarget)
	if err != nil || !info.IsDir() {
		return "", errors.New("la ruta autorizada debe ser un directorio válido")
	}

	rel, err := filepath.Rel(realRoot, realTarget)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", errors.New("ruta fuera del directorio autorizado SOPORTE_ALLOWED_ROOT")
	}
	return realTarget, nil
}

// NewManager initializes the persistent chromem-go index, building from docsDir if needed.
func NewManager(
	ctx context.Context,
	docsDir, allowedRoot, indexDir string,
	emb embedder.Embedder,
	threshold float64,
	maxChunk int,
) (*Manager, error) {
	m := &Manager{
		docsDir:     docsDir,
		allowedRoot: allowedRoot,
		indexDir:    indexDir,
		embedder:    emb,
		threshold:   threshold,
		maxChunk:    maxChunk,
	}

	if err := m.loadExisting(); err == nil {
		return m, nil
	}
	if _, err := m.Reindex(ctx, ""); err != nil {
		return nil, err
	}
	return m, nil
}

func (m *Manager) embedFunc() chromem.EmbeddingFunc {
	return func(ctx context.Context, text string) ([]float32, error) {
		return m.embedder.Embed(ctx, text)
	}
}

func (m *Manager) activeIndexDir() string {
	return filepath.Join(m.indexDir, "active")
}

func (m *Manager) loadExisting() error {
	activeDir := m.activeIndexDir()
	statePath := filepath.Join(activeDir, stateFileName)
	snapPath := filepath.Join(activeDir, snapshotFileName)

	stateBytes, err := os.ReadFile(statePath)
	if err != nil {
		return err
	}
	snapBytes, err := os.ReadFile(snapPath)
	if err != nil {
		return err
	}

	var st IndexState
	if err := json.Unmarshal(stateBytes, &st); err != nil {
		return err
	}
	var snap persistedSnapshot
	if err := json.Unmarshal(snapBytes, &snap); err != nil {
		return err
	}

	db, err := chromem.NewPersistentDB(activeDir, false)
	if err != nil {
		return err
	}
	ef := m.embedFunc()
	prodCol, err := db.GetOrCreateCollection(collectionProductos, nil, ef)
	if err != nil {
		return err
	}
	polCol, err := db.GetOrCreateCollection(collectionPoliticas, nil, ef)
	if err != nil {
		return err
	}

	m.mu.Lock()
	defer m.mu.Unlock()
	m.db = db
	m.prodCol = prodCol
	m.polCol = polCol
	m.snapshot = snap
	m.state = st
	return nil
}

// Reindex builds a brand new chromem-go index in staging and swaps atomically only on success.
func (m *Manager) Reindex(ctx context.Context, requestedPath string) (ReindexarOutput, error) {
	resolvedDir, err := ValidateAuthorizedPath(requestedPath, m.docsDir, m.allowedRoot)
	if err != nil {
		return ReindexarOutput{}, err
	}

	csvRes, docs, polChunks, err := catalog.LoadDirectoryDocs(resolvedDir, m.maxChunk)
	if err != nil {
		return ReindexarOutput{}, err
	}
	if len(csvRes.Items) == 0 && len(polChunks) == 0 {
		return ReindexarOutput{}, errors.New("no hay filas válidas ni documentos Markdown para indexar")
	}

	if err := os.MkdirAll(m.indexDir, 0o755); err != nil {
		return ReindexarOutput{}, fmt.Errorf("no se pudo preparar directorio raíz del índice: %w", err)
	}
	stagingDir, err := os.MkdirTemp(m.indexDir, ".soporte-staging-*")
	if err != nil {
		return ReindexarOutput{}, fmt.Errorf("no se pudo crear directorio staging: %w", err)
	}
	cleanupStaging := true
	defer func() {
		if cleanupStaging {
			_ = os.RemoveAll(stagingDir)
		}
	}()

	db, err := chromem.NewPersistentDB(stagingDir, false)
	if err != nil {
		return ReindexarOutput{}, fmt.Errorf("no se pudo inicializar índice temporal: %w", err)
	}
	ef := m.embedFunc()
	prodCol, err := db.GetOrCreateCollection(collectionProductos, nil, ef)
	if err != nil {
		return ReindexarOutput{}, err
	}
	polCol, err := db.GetOrCreateCollection(collectionPoliticas, nil, ef)
	if err != nil {
		return ReindexarOutput{}, err
	}

	if len(csvRes.Items) > 0 {
		prodDocs := make([]chromem.Document, 0, len(csvRes.Items))
		for _, item := range csvRes.Items {
			recetaTxt := "sin receta"
			if item.RequiereReceta {
				recetaTxt = "requiere receta medica"
			}
			content := fmt.Sprintf("%s %s %s %s %s", item.Producto, item.Presentacion, item.Categoria, item.Laboratorio, recetaTxt)
			prodDocs = append(prodDocs, chromem.Document{
				ID:      fmt.Sprintf("csv_fila_%d", item.Fila),
				Content: content,
				Metadata: map[string]string{
					"producto":         item.Producto,
					"presentacion":     item.Presentacion,
					"categoria":        item.Categoria,
					"laboratorio":      item.Laboratorio,
					"precio_q":         fmt.Sprintf("%.2f", item.PrecioQ),
					"requiere_receta":  strconv.FormatBool(item.RequiereReceta),
					"archivo":          item.Archivo,
					"fila":             strconv.Itoa(item.Fila),
					"texto_referencia": item.TextoReferencia,
				},
			})
		}
		if err := prodCol.AddDocuments(ctx, prodDocs, runtime.NumCPU()); err != nil {
			return ReindexarOutput{}, fmt.Errorf("falló la vectorización del catálogo: %w", err)
		}
	}

	if len(polChunks) > 0 {
		pDocs := make([]chromem.Document, 0, len(polChunks))
		for _, chunk := range polChunks {
			content := fmt.Sprintf("%s\n%s", chunk.Seccion, chunk.Fragmento)
			pDocs = append(pDocs, chromem.Document{
				ID:      chunk.ChunkID,
				Content: content,
				Metadata: map[string]string{
					"doc_id":    chunk.DocID,
					"archivo":   chunk.Archivo,
					"seccion":   chunk.Seccion,
					"fragmento": chunk.Fragmento,
				},
			})
		}
		if err := polCol.AddDocuments(ctx, pDocs, runtime.NumCPU()); err != nil {
			return ReindexarOutput{}, fmt.Errorf("falló la vectorización de políticas: %w", err)
		}
	}

	docsText := make(map[string]string, len(docs))
	for _, d := range docs {
		docsText[d.ID] = d.Contenido
	}
	snap := persistedSnapshot{
		Items:     csvRes.Items,
		Discarded: csvRes.Discarded,
		Docs:      docs,
		DocsText:  docsText,
	}
	totalChunks := len(csvRes.Items) + len(polChunks)
	newState := IndexState{
		UltimaIndexacion:         time.Now().UTC().Format(time.RFC3339),
		TotalDocumentos:          len(docs),
		TotalFragmentos:          totalChunks,
		FilasCatalogoValidas:     len(csvRes.Items),
		FilasCatalogoDescartadas: len(csvRes.Discarded),
		ModeloEmbeddings:         m.embedder.ModelName(),
		EstrategiaFragmentacion:  "por_fila_csv_y_seccion_markdown",
		TamanoFragmento:          m.maxChunk,
		UmbralSimilitud:          m.threshold,
		RutaActiva:               filepath.Base(resolvedDir),
	}

	stateBytes, _ := json.MarshalIndent(newState, "", "  ")
	if err := os.WriteFile(filepath.Join(stagingDir, stateFileName), stateBytes, 0o644); err != nil {
		return ReindexarOutput{}, err
	}
	snapBytes, _ := json.MarshalIndent(snap, "", "  ")
	if err := os.WriteFile(filepath.Join(stagingDir, snapshotFileName), snapBytes, 0o644); err != nil {
		return ReindexarOutput{}, err
	}

	// Swap staging -> activeDir atomically under write lock; rollback on rename error.
	m.mu.Lock()
	defer m.mu.Unlock()

	activeDir := m.activeIndexDir()
	backupDir := ""
	if _, statErr := os.Stat(activeDir); statErr == nil {
		backupDir = filepath.Join(m.indexDir, fmt.Sprintf(".soporte-bak-%d", time.Now().UnixNano()))
		if err := os.Rename(activeDir, backupDir); err != nil {
			return ReindexarOutput{}, fmt.Errorf("no se pudo rotar el índice previo: %w", err)
		}
	}
	if err := os.Rename(stagingDir, activeDir); err != nil {
		if backupDir != "" {
			_ = os.Rename(backupDir, activeDir)
		}
		return ReindexarOutput{}, fmt.Errorf("no se pudo activar el nuevo índice: %w", err)
	}
	cleanupStaging = false
	if backupDir != "" {
		_ = os.RemoveAll(backupDir)
	}

	activeDB, err := chromem.NewPersistentDB(activeDir, false)
	if err != nil {
		return ReindexarOutput{}, err
	}
	activeProd, err := activeDB.GetOrCreateCollection(collectionProductos, nil, ef)
	if err != nil {
		return ReindexarOutput{}, err
	}
	activePol, err := activeDB.GetOrCreateCollection(collectionPoliticas, nil, ef)
	if err != nil {
		return ReindexarOutput{}, err
	}

	m.db = activeDB
	m.prodCol = activeProd
	m.polCol = activePol
	m.snapshot = snap
	m.state = newState

	return ReindexarOutput{
		Estado:                   "reindexado",
		RutaAutorizada:           filepath.Base(resolvedDir),
		DocumentosIndexados:      newState.TotalDocumentos,
		FragmentosIndexados:      newState.TotalFragmentos,
		FilasCatalogoValidas:     newState.FilasCatalogoValidas,
		FilasCatalogoDescartadas: newState.FilasCatalogoDescartadas,
		IndiceAnteriorPreservado: true,
	}, nil
}

func (m *Manager) State() IndexState {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.state
}

func (m *Manager) Documents() []catalog.DocumentRecord {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]catalog.DocumentRecord, len(m.snapshot.Docs))
	copy(out, m.snapshot.Docs)
	return out
}

func (m *Manager) DocumentContent(docID string) (catalog.DocumentRecord, string, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	normID := strings.TrimSpace(docID)
	for _, d := range m.snapshot.Docs {
		if d.ID == normID || strings.EqualFold(d.Archivo, normID) {
			return d, m.snapshot.DocsText[d.ID], true
		}
	}
	return catalog.DocumentRecord{}, "", false
}

// BuscarProducto performs vector search strictly filtered by similarity >= threshold.
func (m *Manager) BuscarProducto(ctx context.Context, consulta string, k int) (BuscarProductoOutput, error) {
	m.mu.RLock()
	prodCol := m.prodCol
	threshold := m.threshold
	m.mu.RUnlock()

	if prodCol == nil || prodCol.Count() == 0 {
		return BuscarProductoOutput{
			Encontrado: false,
			Resultados: []ProductoMatch{},
			Mensaje:    "El catálogo indexado no contiene productos disponibles.",
		}, nil
	}

	limit := k
	if limit > prodCol.Count() {
		limit = prodCol.Count()
	}
	results, err := prodCol.Query(ctx, consulta, limit, nil, nil)
	if err != nil {
		return BuscarProductoOutput{}, err
	}

	matches := make([]ProductoMatch, 0, len(results))
	for _, r := range results {
		sim := math.Round(float64(r.Similarity)*10000) / 10000
		if sim < threshold {
			continue
		}
		precio, _ := strconv.ParseFloat(r.Metadata["precio_q"], 64)
		fila, _ := strconv.Atoi(r.Metadata["fila"])
		reqReceta, _ := strconv.ParseBool(r.Metadata["requiere_receta"])
		matches = append(matches, ProductoMatch{
			Producto:         r.Metadata["producto"],
			Presentacion:     r.Metadata["presentacion"],
			Categoria:        r.Metadata["categoria"],
			Laboratorio:      r.Metadata["laboratorio"],
			PrecioQ:          precio,
			RequiereReceta:   reqReceta,
			PuntajeSimilitud: sim,
			Fuente: FuenteCatalogo{
				Tipo:            "catalogo_csv",
				Archivo:         r.Metadata["archivo"],
				Fila:            fila,
				TextoReferencia: r.Metadata["texto_referencia"],
			},
		})
	}

	sort.Slice(matches, func(i, j int) bool {
		if matches[i].PuntajeSimilitud != matches[j].PuntajeSimilitud {
			return matches[i].PuntajeSimilitud > matches[j].PuntajeSimilitud
		}
		return matches[i].Fuente.Fila < matches[j].Fuente.Fila
	})

	if len(matches) == 0 {
		return BuscarProductoOutput{
			Encontrado: false,
			Resultados: []ProductoMatch{},
			Mensaje:    "Ningún producto del catálogo superó el umbral mínimo de similitud.",
		}, nil
	}

	return BuscarProductoOutput{
		Encontrado: true,
		Resultados: matches,
	}, nil
}

// ConsultarPrecio enforces normalized exact match on producto (and optional presentacion) with zero invented prices.
func (m *Manager) ConsultarPrecio(producto, presentacion string) ConsultarPrecioOutput {
	m.mu.RLock()
	items := m.snapshot.Items
	discarded := m.snapshot.Discarded
	m.mu.RUnlock()

	prodTrim := strings.TrimSpace(producto)
	presTrim := strings.TrimSpace(presentacion)
	prodNorm := catalog.NormalizeText(prodTrim)
	presNorm := catalog.NormalizeText(presTrim)

	var matched []catalog.CatalogItem
	for _, it := range items {
		if it.ProductoNorm == prodNorm {
			matched = append(matched, it)
		}
	}

	if len(matched) == 0 {
		for _, d := range discarded {
			if d.ProductoNorm == prodNorm && (presNorm == "" || d.PresentacionNorm == presNorm) {
				var presPtr *string
				if presTrim != "" {
					presPtr = &presTrim
				}
				return ConsultarPrecioOutput{
					Encontrado:        false,
					RequierePrecision: false,
					Motivo:            "fila_incompleta",
					Producto:          prodTrim,
					Presentacion:      presPtr,
					PrecioQ:           nil,
					PrecioFormateado:  nil,
					Fuente:            nil,
					Mensaje:           fmt.Sprintf("La fila del catálogo para '%s' está incompleta o carece de precio válido; no se calcula ningún importe.", prodTrim),
				}
			}
		}
		var presPtr *string
		if presTrim != "" {
			presPtr = &presTrim
		}
		return ConsultarPrecioOutput{
			Encontrado:        false,
			RequierePrecision: false,
			Motivo:            "producto_no_encontrado",
			Producto:          prodTrim,
			Presentacion:      presPtr,
			PrecioQ:           nil,
			PrecioFormateado:  nil,
			Fuente:            nil,
			Mensaje:           fmt.Sprintf("No existe una fila exacta en el catálogo indexado para '%s'; no se proporciona precio estimado.", prodTrim),
		}
	}

	if presNorm == "" {
		if len(matched) > 1 {
			opciones := make([]OpcionPresentacion, 0, len(matched))
			for _, it := range matched {
				opciones = append(opciones, OpcionPresentacion{
					Presentacion:     it.Presentacion,
					PrecioQ:          it.PrecioQ,
					PrecioFormateado: it.PrecioFormateado,
					RequiereReceta:   it.RequiereReceta,
					Fuente: FuenteCatalogo{
						Tipo:            "catalogo_csv",
						Archivo:         it.Archivo,
						Fila:            it.Fila,
						TextoReferencia: it.TextoReferencia,
					},
				})
			}
			return ConsultarPrecioOutput{
				Encontrado:        false,
				RequierePrecision: true,
				Motivo:            "multiples_presentaciones",
				Producto:          matched[0].Producto,
				Presentacion:      nil,
				PrecioQ:           nil,
				PrecioFormateado:  nil,
				Fuente:            nil,
				Opciones:          opciones,
				Mensaje:           fmt.Sprintf("Existen múltiples presentaciones para '%s'. Especifique la presentación exacta deseada.", matched[0].Producto),
			}
		}

		it := matched[0]
		pres := it.Presentacion
		precio := it.PrecioQ
		fmtPrecio := it.PrecioFormateado
		req := it.RequiereReceta
		return ConsultarPrecioOutput{
			Encontrado:        true,
			RequierePrecision: false,
			Producto:          it.Producto,
			Presentacion:      &pres,
			PrecioQ:           &precio,
			PrecioFormateado:  &fmtPrecio,
			RequiereReceta:    &req,
			Fuente: &FuenteCatalogo{
				Tipo:            "catalogo_csv",
				Archivo:         it.Archivo,
				Fila:            it.Fila,
				TextoReferencia: it.TextoReferencia,
			},
		}
	}

	for _, it := range matched {
		if it.PresentacionNorm == presNorm {
			pres := it.Presentacion
			precio := it.PrecioQ
			fmtPrecio := it.PrecioFormateado
			req := it.RequiereReceta
			return ConsultarPrecioOutput{
				Encontrado:        true,
				RequierePrecision: false,
				Producto:          it.Producto,
				Presentacion:      &pres,
				PrecioQ:           &precio,
				PrecioFormateado:  &fmtPrecio,
				RequiereReceta:    &req,
				Fuente: &FuenteCatalogo{
					Tipo:            "catalogo_csv",
					Archivo:         it.Archivo,
					Fila:            it.Fila,
					TextoReferencia: it.TextoReferencia,
				},
			}
		}
	}

	for _, d := range discarded {
		if d.ProductoNorm == prodNorm && d.PresentacionNorm == presNorm {
			return ConsultarPrecioOutput{
				Encontrado:        false,
				RequierePrecision: false,
				Motivo:            "fila_incompleta",
				Producto:          matched[0].Producto,
				Presentacion:      &presTrim,
				PrecioQ:           nil,
				PrecioFormateado:  nil,
				Fuente:            nil,
				Mensaje:           fmt.Sprintf("La presentación '%s' de '%s' está registrada como fila incompleta sin precio válido.", presTrim, matched[0].Producto),
			}
		}
	}

	return ConsultarPrecioOutput{
		Encontrado:        false,
		RequierePrecision: false,
		Motivo:            "presentacion_no_encontrada",
		Producto:          matched[0].Producto,
		Presentacion:      &presTrim,
		PrecioQ:           nil,
		PrecioFormateado:  nil,
		Fuente:            nil,
		Mensaje:           fmt.Sprintf("No existe la presentación '%s' para '%s' en el catálogo indexado.", presTrim, matched[0].Producto),
	}
}

// ConsultarPolitica queries Markdown policy chunks strictly above similarity threshold.
func (m *Manager) ConsultarPolitica(ctx context.Context, pregunta string) (ConsultarPoliticaOutput, error) {
	m.mu.RLock()
	polCol := m.polCol
	threshold := m.threshold
	m.mu.RUnlock()

	if polCol == nil || polCol.Count() == 0 {
		return ConsultarPoliticaOutput{
			Encontrado: false,
			Respuesta:  "No existen documentos de políticas indexados.",
			Citas:      []FuentePolitica{},
		}, nil
	}

	limit := 4
	if limit > polCol.Count() {
		limit = polCol.Count()
	}
	results, err := polCol.Query(ctx, pregunta, limit, nil, nil)
	if err != nil {
		return ConsultarPoliticaOutput{}, err
	}

	citas := make([]FuentePolitica, 0, len(results))
	for _, r := range results {
		if float64(r.Similarity) < threshold {
			continue
		}
		citas = append(citas, FuentePolitica{
			Tipo:      "politica_md",
			Archivo:   r.Metadata["archivo"],
			Seccion:   r.Metadata["seccion"],
			Fragmento: r.Metadata["fragmento"],
		})
	}

	if len(citas) == 0 {
		return ConsultarPoliticaOutput{
			Encontrado: false,
			Respuesta:  "No se encontró ninguna política publicada en los documentos locales que respalde esa consulta.",
			Citas:      []FuentePolitica{},
		}, nil
	}

	top := citas[0]
	respuesta := fmt.Sprintf("Según %s (%s): %s", top.Archivo, top.Seccion, top.Fragmento)
	return ConsultarPoliticaOutput{
		Encontrado: true,
		Respuesta:  respuesta,
		Fuente:     &top,
		Citas:      citas,
	}, nil
}
