// Utilidad de desarrollo para emitir un JWT HS256 temporal (5 min) usando ROBOTIN_JWT_SECRET.
package main

import (
	"flag"
	"fmt"
	"log"
	"os"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

func main() {
	sub := flag.String("sub", "1", "Claim sub del token (ej. 1 para gerente o 15 para cliente)")
	rol := flag.String("rol", "gerente", "Claim rol (cliente, farmaceutico o gerente)")
	ttl := flag.Duration("ttl", 5*time.Minute, "Vigencia del token")
	clienteID := flag.Int("cliente-id", 15, "Claim cliente_id (requerido para rol cliente)")
	sucursalID := flag.Int("sucursal-id", 2, "Claim sucursal_id (requerido para rol farmaceutico)")
	flag.Parse()

	secret := strings.TrimSpace(os.Getenv("ROBOTIN_JWT_SECRET"))
	if secret == "" {
		log.Fatal("falta ROBOTIN_JWT_SECRET en el entorno")
	}
	issuer := strings.TrimSpace(os.Getenv("ROBOTIN_JWT_ISSUER"))
	if issuer == "" {
		issuer = "robotin"
	}

	now := time.Now().UTC()
	claims := jwt.MapClaims{
		"iss": issuer,
		"sub": *sub,
		"rol": *rol,
		"iat": now.Unix(),
		"exp": now.Add(*ttl).Unix(),
	}
	if *rol == "cliente" {
		claims["cliente_id"] = *clienteID
	}
	if *rol == "farmaceutico" && !strings.HasPrefix(*sub, "svc-") {
		claims["sucursal_id"] = *sucursalID
	}

	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := tok.SignedString([]byte(secret))
	if err != nil {
		log.Fatalf("no se pudo firmar el token: %v", err)
	}
	fmt.Println(signed)
}
