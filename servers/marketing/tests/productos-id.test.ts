import { describe, expect, it, vi } from "vitest";
import { BaseDatosMCPClient } from "../src/dbClient.js";

function createClient() {
  return new BaseDatosMCPClient({
    endpointUrl: "http://localhost:8004/mcp",
    jwtSecret: "fixture-local",
    jwtIssuer: "robotin",
    serviceSub: "test",
    pageSize: 10,
  });
}

describe("búsqueda de productos por ID para recomendaciones", () => {
  it.each(["3", "ID 3", "ID_3", "id-3"])("resuelve %s en el catálogo autorizado", async (input) => {
    const client = createClient();
    const consultar = vi.spyOn(client, "consultar").mockResolvedValue({
      columnas: ["producto_id", "nombre", "presentacion", "requiere_receta"],
      filas: [[3, "Demo", "Tableta", false]],
    } as Awaited<ReturnType<typeof client.consultar>>);

    await expect(client.resolveProducts(input)).resolves.toEqual([
      { producto_id: 3, nombre: "Demo", presentacion: "Tableta", requiere_receta: false },
    ]);
    expect(consultar).toHaveBeenCalledExactlyOnceWith(expect.stringContaining("WHERE producto_id = 3"), 1);
  });

  it("descarta identificadores fuera del rango de PostgreSQL", async () => {
    const client = createClient();
    const consultar = vi.spyOn(client, "consultar");
    await expect(client.resolveProducts("ID 4294967296")).resolves.toEqual([]);
    expect(consultar).not.toHaveBeenCalled();
  });
});
