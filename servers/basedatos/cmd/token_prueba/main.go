// Utilidad de desarrollo para emitir un JWT HS256 temporal (5 min) usando
// ROBOTIN_JWT_SECRET desde el entorno. Nunca imprime el secreto ni lo guarda en Git.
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
	sub := flag.String("sub", "svc-medicina", "Claim sub del token (ej. svc-medicina)")
	rol := flag.String("rol", "farmaceutico", "Claim rol (cliente, farmaceutico o gerente)")
	ttl := flag.Duration("ttl", 5*time.Minute, "Vigencia del token")
	sucursalID := flag.Int("sucursal-id", 0, "Claim sucursal_id (solo farmaceutico humano)")
	clienteID := flag.Int("cliente-id", 0, "Claim cliente_id (solo cliente)")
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
	if *sucursalID > 0 {
		claims["sucursal_id"] = *sucursalID
	} else if *rol == "farmaceutico" && !strings.HasPrefix(*sub, "svc-") {
		claims["sucursal_id"] = 1
	}
	if *clienteID > 0 {
		claims["cliente_id"] = *clienteID
	} else if *rol == "cliente" {
		claims["cliente_id"] = 15
	}

	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := tok.SignedString([]byte(secret))
	if err != nil {
		log.Fatalf("no se pudo firmar el token: %v", err)
	}
	fmt.Println(signed)
}
