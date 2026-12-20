package sqlguard

import (
	"errors"
	"fmt"
	"regexp"
	"strings"
	"unicode"
)

var forbiddenKeywords = map[string]bool{
	"INSERT":     true,
	"UPDATE":     true,
	"DELETE":     true,
	"MERGE":      true,
	"DROP":       true,
	"ALTER":      true,
	"CREATE":     true,
	"TRUNCATE":   true,
	"COPY":       true,
	"GRANT":      true,
	"REVOKE":     true,
	"CALL":       true,
	"DO":         true,
	"SET":        true,
	"RESET":      true,
	"VACUUM":     true,
	"ANALYZE":    true,
	"EXPLAIN":    true,
	"LOCK":       true,
	"BEGIN":      true,
	"COMMIT":     true,
	"ROLLBACK":   true,
	"SAVEPOINT":  true,
	"PREPARE":    true,
	"EXECUTE":    true,
	"DEALLOCATE": true,
	"LISTEN":     true,
	"NOTIFY":     true,
	"LOAD":       true,
	"REINDEX":    true,
	"CLUSTER":    true,
	"COMMENT":    true,
	"SECURITY":   true,
	"INTO":       true,
}

var validIdent = regexp.MustCompile(`^[a-z_][a-z0-9_]*$`)

type ValidatedQuery struct {
	OriginalSQL  string
	WrappedSQL   string
	DisplaySQL   string
	LimitApplied int
}

type ValidatedExplain struct {
	OriginalSQL string
	ExplainSQL  string
}

// ValidateReadOnlySelect ensures a single read-only SELECT/WITH statement and valid row limit.
func ValidateReadOnlySelect(rawSQL string, limit *int, defaultLimit, maxRows int) (ValidatedQuery, error) {
	effectiveLimit := defaultLimit
	if limit != nil {
		effectiveLimit = *limit
	}
	if effectiveLimit < 1 || effectiveLimit > maxRows {
		return ValidatedQuery{}, fmt.Errorf("limite fuera de rango: debe estar entre 1 y %d", maxRows)
	}

	sqlText, err := validateSingleSelect(rawSQL)
	if err != nil {
		return ValidatedQuery{}, err
	}

	// Fetch limit+1 rows so truncation can be detected accurately.
	wrapped := fmt.Sprintf("SELECT * FROM (%s) AS _robotin_q LIMIT %d", sqlText, effectiveLimit+1)
	display := fmt.Sprintf("SELECT * FROM (%s) AS _robotin_q LIMIT %d", sqlText, effectiveLimit)

	return ValidatedQuery{
		OriginalSQL:  sqlText,
		WrappedSQL:   wrapped,
		DisplaySQL:   display,
		LimitApplied: effectiveLimit,
	}, nil
}

// ValidateExplainSelect ensures EXPLAIN runs strictly without ANALYZE on a single read-only SELECT/WITH.
func ValidateExplainSelect(rawSQL string) (ValidatedExplain, error) {
	sqlText, err := validateSingleSelect(rawSQL)
	if err != nil {
		return ValidatedExplain{}, err
	}
	return ValidatedExplain{
		OriginalSQL: sqlText,
		ExplainSQL:  "EXPLAIN (FORMAT TEXT) " + sqlText,
	}, nil
}

// NormalizeViewName normalizes "vw_x" or "farmacia.vw_x" into schema "farmacia" and bare view name.
func NormalizeViewName(raw string) (string, error) {
	name := strings.ToLower(strings.TrimSpace(raw))
	if name == "" {
		return "", errors.New("el nombre de la vista no puede estar vacío")
	}
	if strings.Contains(name, ".") {
		parts := strings.Split(name, ".")
		if len(parts) != 2 || parts[0] != "farmacia" {
			return "", errors.New("solo se permiten vistas dentro del esquema farmacia")
		}
		name = parts[1]
	}
	if !validIdent.MatchString(name) {
		return "", errors.New("nombre de vista inválido")
	}
	return name, nil
}

func validateSingleSelect(rawSQL string) (string, error) {
	sqlText := strings.TrimSpace(rawSQL)
	if sqlText == "" {
		return "", errors.New("la consulta sql no puede estar vacía")
	}

	// Allow at most one trailing semicolon.
	sqlText = strings.TrimSpace(strings.TrimSuffix(sqlText, ";"))
	if sqlText == "" {
		return "", errors.New("la consulta sql no puede estar vacía")
	}

	tokens, err := scanOutsideQuotes(sqlText)
	if err != nil {
		return "", err
	}
	if len(tokens) == 0 {
		return "", errors.New("la consulta sql no contiene una sentencia válida")
	}

	first := strings.ToUpper(tokens[0])
	if first != "SELECT" && first != "WITH" {
		return "", errors.New("solo se permiten sentencias SELECT de solo lectura")
	}

	for _, tok := range tokens {
		upper := strings.ToUpper(tok)
		if forbiddenKeywords[upper] {
			return "", fmt.Errorf("palabra clave no permitida en consulta de solo lectura: %s", upper)
		}
	}
	return sqlText, nil
}

// scanOutsideQuotes extracts identifier/keyword tokens outside single-quoted literals
// and rejects embedded semicolons, dollar-quoting, or SQL comments.
func scanOutsideQuotes(s string) ([]string, error) {
	var tokens []string
	var cur strings.Builder
	inQuote := false

	flush := func() {
		if cur.Len() > 0 {
			tokens = append(tokens, cur.String())
			cur.Reset()
		}
	}

	for i := 0; i < len(s); i++ {
		ch := s[i]
		if inQuote {
			if ch == '\'' {
				if i+1 < len(s) && s[i+1] == '\'' {
					i++
					continue
				}
				inQuote = false
			}
			continue
		}

		switch ch {
		case '\'':
			flush()
			inQuote = true
		case ';':
			return nil, errors.New("no se permiten múltiples sentencias SQL")
		case '-':
			if i+1 < len(s) && s[i+1] == '-' {
				return nil, errors.New("no se permiten comentarios SQL (--)")
			}
			flush()
		case '/':
			if i+1 < len(s) && s[i+1] == '*' {
				return nil, errors.New("no se permiten comentarios SQL (/* */)")
			}
			flush()
		case '$':
			return nil, errors.New("no se permite dollar-quoting ni parámetros posicionales no resueltos ($)")
		default:
			r := rune(ch)
			if unicode.IsLetter(r) || unicode.IsDigit(r) || ch == '_' {
				cur.WriteByte(ch)
			} else {
				flush()
			}
		}
	}

	if inQuote {
		return nil, errors.New("literal de texto SQL sin cerrar")
	}
	flush()
	return tokens, nil
}
