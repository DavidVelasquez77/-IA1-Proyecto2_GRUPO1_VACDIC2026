export type UserRole = "cliente" | "farmaceutico" | "gerente";

export interface AuthClaims {
  sub: string;
  rol: UserRole;
  cliente_id?: number;
  sucursal_id?: number;
}

export interface ClientRFMRow {
  cliente_id: number;
  ultima_compra: string;
  recencia_dias: number;
  frecuencia_ventas: number;
  monto_total: number;
  ticket_promedio: number;
  categoria_preferida: string;
  sucursal_habitual_id: number | null;
  sucursal_habitual: string;
  lineas_con_descuento: number;
  total_lineas: number;
  pct_uso_promocion: number;
  afiliado_lealtad: number; // 0 o 1
  fecha_registro: string;
}

export interface ProductInventoryRow {
  producto_id: number;
  producto: string;
  principio_activo: string;
  presentacion: string;
  requiere_receta: boolean;
  sucursal_id: number;
  sucursal: string;
  region: string;
  estado_sucursal: string;
  fecha_vigencia: string;
  existencias: number;
}

export interface ClientSaleLine {
  cliente_id: number;
  venta_id: number;
  fecha: string; // YYYY-MM-DD
  categoria: string;
  cantidad: number;
  precio_unitario: number;
  descuento: number;
  afiliado_lealtad: boolean;
  fecha_registro: string | null;
}

export interface BaseDatosQueryResult {
  columnas: string[];
  filas: unknown[][];
  total_filas: number;
  limite_aplicado: number;
  truncado: boolean;
  sql_ejecutado: string;
}

export interface DataProvider {
  fetchClientRFM(referenceDate?: string): Promise<ClientRFMRow[]>;
  fetchClientSaleLines(cutoffDate: string, clienteId?: number): Promise<ClientSaleLine[]>;
  resolveProducts(query: string): Promise<Array<{ producto_id: number; nombre: string; presentacion: string; requiere_receta: boolean }>>;
  fetchInventoryByProductIds(productIds: number[]): Promise<ProductInventoryRow[]>;
}

export interface KEvaluationEntry {
  k: number;
  inercia: number;
  silueta: number;
}

export interface KEvaluationResult {
  k_min_solicitado: number;
  k_max_solicitado: number;
  k_min_aplicado: number;
  k_max_aplicado: number;
  total_clientes: number;
  variables_usadas: string[];
  variables_excluidas_constantes: string[];
  tabla: KEvaluationEntry[];
  k_sugerido: number;
  justificacion: string;
}

export interface SegmentSummary {
  segmento_id: number;
  nombre: string;
  tamano: number;
  porcentaje_clientes: number;
  centroide_original: Record<string, number>;
  categorias_principales: string[];
  sucursales_principales: string[];
  variables_representativas: string[];
}

export interface SegmentationState {
  segmentacion_id: string;
  fecha: string;
  fecha_referencia_rfm: string;
  k: number;
  silueta: number;
  inercia: number;
  total_clientes: number;
  variables_usadas: string[];
  variables_excluidas_constantes: string[];
  means: Record<string, number>;
  stds: Record<string, number>;
  scaledCentroids: number[][];
  clientAssignments: Map<number, { segmento_id: number; distancia: number; rfm: ClientRFMRow }>;
  segmentos: SegmentSummary[];
}

export interface CampaignProposal {
  segmento_id: number;
  nombre_segmento: string;
  objetivo: string;
  productos_foco: string[];
  canal: string;
  descuento_sugerido_pct: number;
  mensaje: string;
  metrica_exito: string;
  justificacion: string;
}

export interface ChurnFeatureMeta {
  nombre: string;
  tipo: string;
  nulo_estrategia: string;
  media_train: number;
  std_train: number;
  direccion_riesgo: "mayor_aumenta_riesgo" | "menor_aumenta_riesgo";
  importancia_global: number;
}

export interface ChurnSegmenter {
  metodo: "kmeans_rfm_estandarizado";
  variables: string[];
  medianas: number[];
  media: number[];
  escala: number[];
  centros_escalados: number[][];
  k: number;
}

export interface ChurnMetrics {
  schema_version: string;
  version_modelo: string;
  modelo_version?: string;
  run_id: string;
  fecha_corte: string;
  corte_operativo?: string;
  horizonte_dias: number;
  ventana_features_dias: number;
  es_fixture: boolean;
  clasificador: string;
  clase_positiva: number;
  clases?: number[];
  indice_probabilidad_positiva: number;
  umbral: number;
  metricas: {
    precision: number;
    recall: number;
    f1: number;
    roc_auc: number | null;
    baseline_recencia_45d_f1: number;
    delta_f1_vs_baseline?: number;
    advertencia_una_clase?: boolean;
  };
  matriz_confusion: { tn: number; fp: number; fn: number; tp: number };
  costos?: Record<string, number | string>;
  features: ChurnFeatureMeta[];
  segmentacion_features?: ChurnSegmenter;
  onnx: {
    input_name: string;
    input_dtype: string;
    input_shape: [number | null, number];
    output_label_name: string;
    output_prob_name: string;
    output_prob_shape?: [number | null, number];
    zipmap?: boolean;
    opset?: number | null;
    features_order: string[];
  };
  paridad_python?: {
    tolerancia?: number;
    vector_completo?: {
      values: Array<number | null>;
      prob_onnx_py: number;
      prob_sklearn?: number;
      en_riesgo?: boolean;
    };
    vector_con_nan_antiguedad?: {
      values: Array<number | null>;
      prob_onnx_py: number;
      prob_sklearn?: number;
      en_riesgo?: boolean;
    };
  };
}

export interface AssociationRule {
  antecedentes: number[];
  antecedentes_nombres: string[];
  consecuentes: number[];
  consecuentes_nombres: string[];
  soporte: number;
  confianza: number;
  lift: number;
  tipo_regla: "simple" | "multi_antecedente";
}

export interface RulesPackage {
  schema_version: string;
  reglas_version: string;
  run_id: string;
  fecha_corte: string;
  es_fixture: boolean;
  parametros: {
    algoritmo: string;
    granularidad: string;
    min_support: number;
    min_confidence: number;
    min_lift: number;
    solo_un_antecedente_en_consulta_simple?: boolean;
    orden?: string[];
  };
  reglas: AssociationRule[];
}

export interface RulesMetrics {
  schema_version: string;
  reglas_version: string;
  run_id: string;
  fecha_corte: string;
  es_fixture: boolean;
  evaluacion_top_5?: Record<string, number>;
  resumen_reglas?: Record<string, number>;
  datos?: Record<string, number>;
  propuestas_comerciales?: Array<Record<string, unknown>>;
}

export interface ParsedPackageManifest {
  schema_version: string | null;
  run_id: string | null;
  fecha_corte: string | null;
  es_fixture: boolean | null;
  generado_en: string | null;
  format: "pipeline_v1" | "legacy_fixture";
  abandono: {
    modelRel: string;
    metricsRel: string;
    expectedVersion: string | null;
    sha256: Record<string, string>;
  };
  reglas: {
    rulesRel: string;
    metricsRel: string;
    expectedVersion: string | null;
    sha256: Record<string, string>;
  };
}
