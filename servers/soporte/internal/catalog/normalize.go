package catalog

import (
	"strings"
	"unicode"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"
)

// NormalizeText lowercases, removes diacritics, and collapses whitespace runs.
func NormalizeText(input string) string {
	trimmed := strings.TrimSpace(strings.ToLower(input))
	if trimmed == "" {
		return ""
	}
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	cleaned, _, err := transform.String(t, trimmed)
	if err != nil {
		cleaned = trimmed
	}
	fields := strings.Fields(cleaned)
	return strings.Join(fields, " ")
}

// Tokenize normalized words for lexical/hash helpers.
func Tokenize(input string) []string {
	normText := NormalizeText(input)
	if normText == "" {
		return nil
	}
	var out []string
	var cur strings.Builder
	for _, r := range normText {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			cur.WriteRune(r)
		} else if cur.Len() > 0 {
			out = append(out, cur.String())
			cur.Reset()
		}
	}
	if cur.Len() > 0 {
		out = append(out, cur.String())
	}
	return out
}
