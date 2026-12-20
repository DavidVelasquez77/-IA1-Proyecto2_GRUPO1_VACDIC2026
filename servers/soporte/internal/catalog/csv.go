package catalog

import (
	"bytes"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

var ExpectedCSVHeaders = []string{
	"producto",
	"presentacion",
	"categoria",
	"laboratorio",
	"precio_q",
	"requiere_receta",
}

type CatalogItem struct {
	Producto         string  `json:"producto"`
	ProductoNorm     string  `json:"producto_norm"`
	Presentacion     string  `json:"presentacion"`
	PresentacionNorm string  `json:"presentacion_norm"`
	Categoria        string  `json:"categoria"`
	Laboratorio      string  `json:"laboratorio"`
	PrecioQ          float64 `json:"precio_q"`
	PrecioFormateado string  `json:"precio_formateado"`
	RequiereReceta   bool    `json:"requiere_receta"`
	Archivo          string  `json:"archivo"`
	Fila             int     `json:"fila"`
	TextoReferencia  string  `json:"texto_referencia"`
}

type DiscardedRow struct {
	Archivo          string `json:"archivo"`
	Fila             int    `json:"fila"`
	Producto         string `json:"producto"`
	ProductoNorm     string `json:"producto_norm"`
	Presentacion     string `json:"presentacion"`
	PresentacionNorm string `json:"presentacion_norm"`
	Motivo           string `json:"motivo"`
}

type CSVLoadResult struct {
	Items     []CatalogItem  `json:"items"`
	Discarded []DiscardedRow `json:"discarded"`
	RawText   string         `json:"-"`
}

// LoadCatalogCSV parses catalogo.csv strictly preserving 1-based row numbers (header = fila 1).
func LoadCatalogCSV(csvPath string) (CSVLoadResult, error) {
	rawBytes, err := os.ReadFile(csvPath)
	if err != nil {
		return CSVLoadResult{}, fmt.Errorf("no se pudo leer %s: %w", filepath.Base(csvPath), err)
	}
	rawBytes = bytes.TrimPrefix(rawBytes, []byte{0xEF, 0xBB, 0xBF})

	reader := csv.NewReader(bytes.NewReader(rawBytes))
	reader.FieldsPerRecord = -1
	reader.TrimLeadingSpace = true

	headerRow, err := reader.Read()
	if err != nil {
		return CSVLoadResult{}, fmt.Errorf("catalogo.csv vacío o ilegible: %w", err)
	}
	if len(headerRow) != len(ExpectedCSVHeaders) {
		return CSVLoadResult{}, fmt.Errorf("encabezados inválidos en catalogo.csv: se esperaban %d columnas (%v), recibió %d",
			len(ExpectedCSVHeaders), ExpectedCSVHeaders, len(headerRow))
	}
	for i, want := range ExpectedCSVHeaders {
		if NormalizeText(headerRow[i]) != want {
			return CSVLoadResult{}, fmt.Errorf("columna %d de catalogo.csv debe ser %q, recibió %q", i+1, want, headerRow[i])
		}
	}

	archivo := filepath.Base(csvPath)
	items := make([]CatalogItem, 0)
	discarded := make([]DiscardedRow, 0)
	var summaryLines []string
	summaryLines = append(summaryLines, strings.Join(ExpectedCSVHeaders, " | "))

	rowNum := 1
	for {
		record, err := reader.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		rowNum++
		if err != nil {
			discarded = append(discarded, DiscardedRow{
				Archivo: archivo,
				Fila:    rowNum,
				Motivo:  "fila_incompleta",
			})
			continue
		}
		if len(record) < len(ExpectedCSVHeaders) {
			prod := ""
			pres := ""
			if len(record) > 0 {
				prod = strings.TrimSpace(record[0])
			}
			if len(record) > 1 {
				pres = strings.TrimSpace(record[1])
			}
			discarded = append(discarded, DiscardedRow{
				Archivo:          archivo,
				Fila:             rowNum,
				Producto:         prod,
				ProductoNorm:     NormalizeText(prod),
				Presentacion:     pres,
				PresentacionNorm: NormalizeText(pres),
				Motivo:           "fila_incompleta",
			})
			continue
		}

		prod := strings.TrimSpace(record[0])
		pres := strings.TrimSpace(record[1])
		cat := strings.TrimSpace(record[2])
		lab := strings.TrimSpace(record[3])
		precioRaw := strings.TrimSpace(record[4])
		recetaRaw := NormalizeText(record[5])

		prodNorm := NormalizeText(prod)
		presNorm := NormalizeText(pres)

		precio, err := parsePositivePrice(precioRaw)
		if prodNorm == "" || presNorm == "" || err != nil {
			discarded = append(discarded, DiscardedRow{
				Archivo:          archivo,
				Fila:             rowNum,
				Producto:         prod,
				ProductoNorm:     prodNorm,
				Presentacion:     pres,
				PresentacionNorm: presNorm,
				Motivo:           "fila_incompleta",
			})
			continue
		}

		reqReceta, okReceta := parseBoolToken(recetaRaw)
		if !okReceta {
			discarded = append(discarded, DiscardedRow{
				Archivo:          archivo,
				Fila:             rowNum,
				Producto:         prod,
				ProductoNorm:     prodNorm,
				Presentacion:     pres,
				PresentacionNorm: presNorm,
				Motivo:           "fila_incompleta",
			})
			continue
		}

		precioFmt := fmt.Sprintf("Q %.2f", precio)
		ref := fmt.Sprintf("%s | %s | %s", prod, pres, precioFmt)
		item := CatalogItem{
			Producto:         prod,
			ProductoNorm:     prodNorm,
			Presentacion:     pres,
			PresentacionNorm: presNorm,
			Categoria:        cat,
			Laboratorio:      lab,
			PrecioQ:          precio,
			PrecioFormateado: precioFmt,
			RequiereReceta:   reqReceta,
			Archivo:          archivo,
			Fila:             rowNum,
			TextoReferencia:  ref,
		}
		items = append(items, item)
		summaryLines = append(summaryLines, fmt.Sprintf("fila %d: %s", rowNum, ref))
	}

	return CSVLoadResult{
		Items:     items,
		Discarded: discarded,
		RawText:   strings.Join(summaryLines, "\n"),
	}, nil
}

func parsePositivePrice(raw string) (float64, error) {
	cleaned := strings.TrimSpace(raw)
	cleaned = strings.TrimPrefix(cleaned, "Q")
	cleaned = strings.TrimPrefix(cleaned, "q")
	cleaned = strings.TrimSpace(cleaned)
	if cleaned == "" {
		return 0, errors.New("precio vacío")
	}
	v, err := strconv.ParseFloat(cleaned, 64)
	if err != nil || math.IsNaN(v) || math.IsInf(v, 0) || v <= 0 {
		return 0, errors.New("precio inválido")
	}
	return math.Round(v*100) / 100, nil
}

func parseBoolToken(normToken string) (bool, bool) {
	switch normToken {
	case "true", "t", "si", "1", "yes":
		return true, true
	case "false", "f", "no", "0":
		return false, true
	default:
		return false, false
	}
}
