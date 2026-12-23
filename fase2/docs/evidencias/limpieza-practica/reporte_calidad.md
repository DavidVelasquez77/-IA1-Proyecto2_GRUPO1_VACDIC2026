# Reporte de calidad · limpieza-manual

Corte `2026-11-29` · datos de prueba: no · idempotencia verificada: sí.

## Antes y después por tabla

| Tabla | Antes (filas) | Después (conservadas) | Corregidas | Descartadas | Cuarentena |
| --- | ---: | ---: | ---: | ---: | ---: |
| sucursal | 4 | 4 | 0 | 0 | 0 |
| cliente | 124 | 120 | 119 | 4 | 0 |
| producto | 20 | 18 | 13 | 2 | 0 |
| venta | 6160 | 5911 | 5911 | 238 | 11 |
| detalle_venta | 8942 | 7951 | 0 | 128 | 863 |

## Decisiones por regla

| Regla | Tabla | Acción | Filas | Llaves | Motivo |
| --- | --- | --- | ---: | --- | --- |
| R03 | producto | corregir | 1 | 10 | Espacios repetidos en categoria. |
| R04 | cliente | corregir | 20 | 2, 7, 15, 23, 35, 47, 51, 52, 58, 61 … | fecha_nacimiento convertida a ISO 8601. |
| R04 | venta | corregir | 5911 | 2244, 3276, 3284, 1268, 423, 704, 2739, 4226, 1265, 2659 … | fecha convertida a ISO 8601. |
| R06 | cliente | anular_campo | 16 | 3, 4, 8, 11, 14, 22, 24, 31, 37, 50 … | fecha_nacimiento ambigua; se deja nulo para revisión. |
| R07 | cliente | anular_campo | 4 | 19, 43, 57, 84 | fecha_nacimiento fuera de rango (futura o edad mayor a 120); se deja nulo. |
| R07 | venta | cuarentena | 11 | 6100, 6099, 6095, 6097, 6090, 6092, 6098, 6093, 6094, 6091 … | fecha posterior al corte 2026-11-29. |
| R08 | cliente | corregir | 39 | 2, 5, 11, 12, 15, 17, 21, 24, 34, 35 … | afiliado_lealtad mapeado a false con la tabla de booleanos. |
| R08 | cliente | corregir | 47 | 1, 4, 6, 7, 8, 9, 10, 13, 14, 16 … | afiliado_lealtad mapeado a true con la tabla de booleanos. |
| R08 | producto | corregir | 9 | 1, 3, 5, 9, 10, 12, 14, 17, 18 | requiere_receta mapeado a false con la tabla de booleanos. |
| R08 | producto | corregir | 4 | 11, 13, 16, 19 | requiere_receta mapeado a true con la tabla de booleanos. |
| R09 | cliente | corregir | 115 | 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 … | genero unificado con la tabla de equivalencias. |
| R09 | cliente | reportar | 5 | 13, 44, 56, 71, 104 | Valores de genero fuera del dominio; se conservan sin forzar. |
| R10 | venta | descartar | 53 | 4019, 1937, 4925, 5021, 5199, 193, 1277, 6079, 4319, 5323 … | sucursal_id vacío en campo obligatorio. |
| R10 | venta | descartar | 127 | 2868, 4834, 190, 3111, 1242, 1926, 5430, 1904, 2833, 4077 … | total vacío en campo obligatorio. |
| R11 | venta | ninguna | 2224 | 3276, 3284, 1265, 1928, 5297, 2696, 4310, 73, 4363, 2231 … | Venta sin cliente identificado; se conserva con nulo. |
| R12 | producto | descartar | 1 | 5 | Duplicado exacto; se conserva una fila. |
| R12 | venta | descartar | 58 | 4927, 961, 3585, 4264, 1670, 5443, 1364, 283, 5611, 475 … | Duplicado exacto; se conserva una fila. |
| R12 | detalle_venta | descartar | 80 | 8135, 6694, 3110, 7594, 8922, 6325, 6444, 5537, 82, 6170 … | Duplicado exacto; se conserva una fila. |
| R13 | cliente | descartar | 4 | 2, 53, 50, 72 | Duplicado lógico tras normalizar; se conserva una fila. |
| R16 | producto | reportar | 6 | 3, 7, 8, 9, 11, 12 | laboratorio con variantes sin equivalencia declarada: ['GENFAR', 'Genfar']. No se unifican. |
| R16 | producto | reportar | 2 | 10, 14 | laboratorio con variantes sin equivalencia declarada: ['PFIZER', 'Pfizer']. No se unifican. |
| R17 | detalle_venta | cuarentena | 592 | 7, 43, 46, 58, 63, 87, 106, 107, 128, 163 … | producto_id 4 existe en producto, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1549 | venta_id 1092 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1589 | venta_id 1121 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1627, 1628 | venta_id 1152 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1660 | venta_id 1174 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1752 | venta_id 1242 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1799 | venta_id 1277 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1833, 1834 | venta_id 1301 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1870, 1871 | venta_id 1326 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1881 | venta_id 1333 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 190 | venta_id 134 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1964 | venta_id 1392 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2099 | venta_id 1483 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2207, 2208 | venta_id 1555 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2221 | venta_id 1564 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2470 | venta_id 1736 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2494, 2495 | venta_id 1750 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2521 | venta_id 1767 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2552, 2553 | venta_id 1787 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2554 | venta_id 1788 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 250 | venta_id 179 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2599, 2600 | venta_id 1812 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 3 | 253, 254, 255 | venta_id 182 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2734, 2735 | venta_id 1897 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 270 | venta_id 190 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2749 | venta_id 1904 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2778, 2779 | venta_id 1926 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 274, 275 | venta_id 193 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 2795, 2796 | venta_id 1937 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2877 | venta_id 1994 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 2904 | venta_id 2013 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3009, 3010 | venta_id 2083 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3092, 3093 | venta_id 2138 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3156 | venta_id 2177 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 32, 33 | venta_id 22 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 314 | venta_id 220 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3187 | venta_id 2202 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3256, 3257 | venta_id 2251 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3271 | venta_id 2260 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 326, 327 | venta_id 228 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3310 | venta_id 2289 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3315, 3316 | venta_id 2293 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3362, 3363 | venta_id 2322 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3487, 3488 | venta_id 2400 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3510 | venta_id 2411 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3524 | venta_id 2420 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 3 | 3551, 3552, 3553 | venta_id 2438 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3602, 3603 | venta_id 2469 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3626, 3627 | venta_id 2486 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3630 | venta_id 2489 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3644, 3645 | venta_id 2498 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3841, 3842 | venta_id 2625 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3858, 3859 | venta_id 2637 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 3900 | venta_id 2663 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3903, 3904 | venta_id 2665 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 382 | venta_id 267 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3934, 3935 | venta_id 2684 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 3946, 3947 | venta_id 2691 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4001, 4002 | venta_id 2725 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4177 | venta_id 2833 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 3 | 4234, 4235, 4236 | venta_id 2868 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 409 | venta_id 288 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4266, 4267 | venta_id 2891 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4343 | venta_id 2940 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4350, 4351 | venta_id 2946 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4451, 4452 | venta_id 3009 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4461 | venta_id 3015 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4495 | venta_id 3037 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4575 | venta_id 3084 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4612 | venta_id 3111 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4615, 4616 | venta_id 3113 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4617 | venta_id 3114 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4627, 4628 | venta_id 3122 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4700 | venta_id 3167 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4714 | venta_id 3176 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4791, 4792 | venta_id 3233 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4885 | venta_id 3304 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 4905 | venta_id 3320 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 4952, 4953 | venta_id 3355 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5007 | venta_id 3393 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5050 | venta_id 3422 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 5058, 5059 | venta_id 3429 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5097 | venta_id 3454 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 5152, 5153 | venta_id 3489 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 5193, 5194 | venta_id 3511 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5196 | venta_id 3513 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5209 | venta_id 3524 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5382 | venta_id 3647 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5443 | venta_id 3690 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5451 | venta_id 3696 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5466 | venta_id 3706 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5502 | venta_id 3730 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 5576, 5577 | venta_id 3775 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5720 | venta_id 3882 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5744 | venta_id 3899 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5773 | venta_id 3918 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5858 | venta_id 3978 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5912 | venta_id 4019 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 5950 | venta_id 4045 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6006, 6007 | venta_id 4077 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6033, 6034 | venta_id 4098 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6045 | venta_id 4105 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6057, 6058 | venta_id 4114 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6069 | venta_id 4124 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6136, 6137 | venta_id 4170 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6160, 6161 | venta_id 4188 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6182 | venta_id 4205 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6227, 6228 | venta_id 4239 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6275, 6276 | venta_id 4273 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6304 | venta_id 4296 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6335, 6336 | venta_id 4319 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6402 | venta_id 4370 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6420 | venta_id 4383 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6425, 6426 | venta_id 4388 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6458, 6459 | venta_id 4411 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6513 | venta_id 4447 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6545 | venta_id 4474 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6564 | venta_id 4487 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6567 | venta_id 4489 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6590, 6591 | venta_id 4505 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6624 | venta_id 4527 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6636 | venta_id 4535 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6640, 6641 | venta_id 4538 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 633 | venta_id 458 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6706, 6707 | venta_id 4585 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6712, 6713 | venta_id 4589 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 6739, 6740 | venta_id 4606 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6746 | venta_id 4611 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6793 | venta_id 4645 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 6979 | venta_id 4768 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7068 | venta_id 4829 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7074 | venta_id 4834 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7174 | venta_id 4905 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7202 | venta_id 4925 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 7294, 7295 | venta_id 4989 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7339 | venta_id 5021 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 7388, 7389 | venta_id 5059 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7530 | venta_id 5154 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7575 | venta_id 5185 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 7593, 7594 | venta_id 5199 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7614 | venta_id 5213 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7727 | venta_id 5293 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 7779, 7780 | venta_id 5323 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7936 | venta_id 5430 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 7975 | venta_id 5457 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8004 | venta_id 5477 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8043, 8044 | venta_id 5502 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8077 | venta_id 5523 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8137, 8138 | venta_id 5562 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8141, 8142 | venta_id 5564 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8147 | venta_id 5569 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8358 | venta_id 5709 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8392, 8393 | venta_id 5735 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8449 | venta_id 5772 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8524 | venta_id 5822 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8533 | venta_id 5828 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8562 | venta_id 5848 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8574 | venta_id 5857 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8578 | venta_id 5860 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8637, 8638 | venta_id 5899 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 818, 819 | venta_id 592 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8790, 8791 | venta_id 5996 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8826 | venta_id 6017 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8921, 8922 | venta_id 6079 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8938 | venta_id 6090 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8939 | venta_id 6091 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8940, 8941 | venta_id 6092 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8942 | venta_id 6093 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8943 | venta_id 6094 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8944 | venta_id 6095 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8945 | venta_id 6096 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8946 | venta_id 6097 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 8947 | venta_id 6098 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8948, 8949 | venta_id 6099 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 8950, 8951 | venta_id 6100 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 882 | venta_id 632 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 903, 904 | venta_id 647 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 919 | venta_id 658 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1055 | venta_id 754 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 3 | 1060, 1061, 1062 | venta_id 758 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1064 | venta_id 760 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1136 | venta_id 808 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1140 | venta_id 810 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1167 | venta_id 829 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1197 | venta_id 852 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1226, 1227 | venta_id 873 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 135, 136 | venta_id 93 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 1316 | venta_id 934 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1349, 1350 | venta_id 958 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 2 | 1405, 1406 | venta_id 997 existe en venta, pero esa fila fue separada en la limpieza. |
| R18 | detalle_venta | descartar | 33 | 172, 445, 1184, 1939, 2023, 2407, 2412, 2719, 2916, 2936 … | cantidad -1 contradice el esquema. |
| R18 | detalle_venta | descartar | 12 | 687, 1090, 4278, 4757, 5354, 5645, 5871, 6015, 6934, 7688 … | cantidad -2 contradice el esquema. |
| R18 | detalle_venta | descartar | 3 | 4125, 5774, 6166 | cantidad -3 contradice el esquema. |
| R20 | producto | descartar | 1 | 4 | precio_venta 0.00 contradice el esquema. |
| R21 | producto | reportar | 1 | 7 | precio_venta atípico pero válido sobre el límite 337.75: 7=1400.00 (percentil 100). Se conserva. |
| R21 | detalle_venta | reportar | 35 | 229, 289, 751, 1027, 1248, 1692, 1708, 2163, 2243, 2245 … | cantidad atípico pero válido sobre el límite 5.00: 229=999 (percentil 100), 289=999 (percentil 100), 751=999 (percentil 100), 1027=999 (percentil 100), 1248=999 (percentil 100), 1692=999 (percentil 100), 1708=999 (percentil 100), 2163=999 (percentil 100), 2243=999 (percentil 100), 2245=999 (percentil 100), 2531=999 (percentil 100), 2812=999 (percentil 100), 3209=999 (percentil 100), 3215=999 (percentil 100), 3975=999 (percentil 100), 4500=999 (percentil 100), 4548=999 (percentil 100), 4738=999 (percentil 100), 4949=999 (percentil 100), 5017=999 (percentil 100), 5494=999 (percentil 100), 5543=999 (percentil 100), 6047=999 (percentil 100), 6094=999 (percentil 100), 6457=999 (percentil 100), 6665=999 (percentil 100), 6732=999 (percentil 100), 7395=999 (percentil 100), 7396=999 (percentil 100), 7675=999 (percentil 100), 8080=999 (percentil 100), 8556=999 (percentil 100), 8681=999 (percentil 100), 8781=999 (percentil 100), 8864=999 (percentil 100). Se conserva. |
| R21 | detalle_venta | reportar | 351 | 15, 76, 82, 83, 119, 152, 166, 178, 204, 217 … | precio_unitario atípico pero válido sobre el límite 175.00: 15=300.00 (percentil 100), 76=250.00 (percentil 98), 82=250.00 (percentil 98), 83=250.00 (percentil 98), 119=180.00 (percentil 97), 152=180.00 (percentil 97), 166=250.00 (percentil 98), 178=180.00 (percentil 97), 204=180.00 (percentil 97), 217=300.00 (percentil 100), 307=180.00 (percentil 97), 320=300.00 (percentil 100), 365=250.00 (percentil 98), 388=300.00 (percentil 100), 404=250.00 (percentil 98), 442=300.00 (percentil 100), 449=250.00 (percentil 98), 455=250.00 (percentil 98), 479=300.00 (percentil 100), 519=250.00 (percentil 98), 538=180.00 (percentil 97), 556=180.00 (percentil 97), 579=250.00 (percentil 98), 672=180.00 (percentil 97), 681=180.00 (percentil 97), 683=300.00 (percentil 100), 718=180.00 (percentil 97), 738=180.00 (percentil 97), 795=250.00 (percentil 98), 802=250.00 (percentil 98), 836=180.00 (percentil 97), 850=250.00 (percentil 98), 853=180.00 (percentil 97), 935=250.00 (percentil 98), 949=180.00 (percentil 97), 978=300.00 (percentil 100), 985=300.00 (percentil 100), 987=300.00 (percentil 100), 996=250.00 (percentil 98), 1043=300.00 (percentil 100), 1180=250.00 (percentil 98), 1186=300.00 (percentil 100), 1189=250.00 (percentil 98), 1190=250.00 (percentil 98), 1210=180.00 (percentil 97), 1214=250.00 (percentil 98), 1246=180.00 (percentil 97), 1281=180.00 (percentil 97), 1301=300.00 (percentil 100), 1322=250.00 (percentil 98), 1361=250.00 (percentil 98), 1369=180.00 (percentil 97), 1388=250.00 (percentil 98), 1398=180.00 (percentil 97), 1409=180.00 (percentil 97), 1410=250.00 (percentil 98), 1453=300.00 (percentil 100), 1519=300.00 (percentil 100), 1530=250.00 (percentil 98), 1569=250.00 (percentil 98), 1637=180.00 (percentil 97), 1641=180.00 (percentil 97), 1647=250.00 (percentil 98), 1679=300.00 (percentil 100), 1735=180.00 (percentil 97), 1758=180.00 (percentil 97), 1769=250.00 (percentil 98), 1785=300.00 (percentil 100), 1807=250.00 (percentil 98), 1824=180.00 (percentil 97), 1845=250.00 (percentil 98), 1851=300.00 (percentil 100), 1856=180.00 (percentil 97), 1902=250.00 (percentil 98), 1903=180.00 (percentil 97), 1914=180.00 (percentil 97), 1916=180.00 (percentil 97), 1952=300.00 (percentil 100), 2004=180.00 (percentil 97), 2011=250.00 (percentil 98), 2059=250.00 (percentil 98), 2063=180.00 (percentil 97), 2076=180.00 (percentil 97), 2084=180.00 (percentil 97), 2122=180.00 (percentil 97), 2126=300.00 (percentil 100), 2140=180.00 (percentil 97), 2172=300.00 (percentil 100), 2175=180.00 (percentil 97), 2200=300.00 (percentil 100), 2212=250.00 (percentil 98), 2226=180.00 (percentil 97), 2242=300.00 (percentil 100), 2254=180.00 (percentil 97), 2267=180.00 (percentil 97), 2379=180.00 (percentil 97), 2380=300.00 (percentil 100), 2441=250.00 (percentil 98), 2507=250.00 (percentil 98), 2550=300.00 (percentil 100), 2563=180.00 (percentil 97), 2566=180.00 (percentil 97), 2577=300.00 (percentil 100), 2578=180.00 (percentil 97), 2618=180.00 (percentil 97), 2650=250.00 (percentil 98), 2726=180.00 (percentil 97), 2733=180.00 (percentil 97), 2760=180.00 (percentil 97), 2770=180.00 (percentil 97), 2776=180.00 (percentil 97), 2798=180.00 (percentil 97), 2810=300.00 (percentil 100), 2827=300.00 (percentil 100), 2838=180.00 (percentil 97), 2846=250.00 (percentil 98), 2850=300.00 (percentil 100), 2851=180.00 (percentil 97), 2921=250.00 (percentil 98), 2924=180.00 (percentil 97), 2946=250.00 (percentil 98), 2947=250.00 (percentil 98), 2977=300.00 (percentil 100), 2987=300.00 (percentil 100), 3053=180.00 (percentil 97), 3058=300.00 (percentil 100), 3086=250.00 (percentil 98), 3108=250.00 (percentil 98), 3148=180.00 (percentil 97), 3155=180.00 (percentil 97), 3183=250.00 (percentil 98), 3377=250.00 (percentil 98), 3388=300.00 (percentil 100), 3418=180.00 (percentil 97), 3441=250.00 (percentil 98), 3455=250.00 (percentil 98), 3482=250.00 (percentil 98), 3539=180.00 (percentil 97), 3655=180.00 (percentil 97), 3696=250.00 (percentil 98), 3700=250.00 (percentil 98), 3724=180.00 (percentil 97), 3730=300.00 (percentil 100), 3739=300.00 (percentil 100), 3760=180.00 (percentil 97), 3810=300.00 (percentil 100), 3868=300.00 (percentil 100), 3883=300.00 (percentil 100), 3911=180.00 (percentil 97), 3926=180.00 (percentil 97), 3927=300.00 (percentil 100), 4009=300.00 (percentil 100), 4082=300.00 (percentil 100), 4091=250.00 (percentil 98), 4106=250.00 (percentil 98), 4132=180.00 (percentil 97), 4190=180.00 (percentil 97), 4198=180.00 (percentil 97), 4204=180.00 (percentil 97), 4217=300.00 (percentil 100), 4221=300.00 (percentil 100), 4290=300.00 (percentil 100), 4300=250.00 (percentil 98), 4331=180.00 (percentil 97), 4378=180.00 (percentil 97), 4386=250.00 (percentil 98), 4427=300.00 (percentil 100), 4465=300.00 (percentil 100), 4489=250.00 (percentil 98), 4503=250.00 (percentil 98), 4546=180.00 (percentil 97), 4559=180.00 (percentil 97), 4560=250.00 (percentil 98), 4641=250.00 (percentil 98), 4649=250.00 (percentil 98), 4661=250.00 (percentil 98), 4673=250.00 (percentil 98), 4697=180.00 (percentil 97), 4786=300.00 (percentil 100), 4894=300.00 (percentil 100), 4903=250.00 (percentil 98), 4924=180.00 (percentil 97), 4966=250.00 (percentil 98), 4979=300.00 (percentil 100), 4982=300.00 (percentil 100), 4991=180.00 (percentil 97), 4996=250.00 (percentil 98), 5006=250.00 (percentil 98), 5037=250.00 (percentil 98), 5060=180.00 (percentil 97), 5077=250.00 (percentil 98), 5090=250.00 (percentil 98), 5091=250.00 (percentil 98), 5092=180.00 (percentil 97), 5120=250.00 (percentil 98), 5199=250.00 (percentil 98), 5290=180.00 (percentil 97), 5300=250.00 (percentil 98), 5337=250.00 (percentil 98), 5353=250.00 (percentil 98), 5367=300.00 (percentil 100), 5371=250.00 (percentil 98), 5372=180.00 (percentil 97), 5380=250.00 (percentil 98), 5392=250.00 (percentil 98), 5403=250.00 (percentil 98), 5416=180.00 (percentil 97), 5531=250.00 (percentil 98), 5534=180.00 (percentil 97), 5575=180.00 (percentil 97), 5591=300.00 (percentil 100), 5592=250.00 (percentil 98), 5605=300.00 (percentil 100), 5607=300.00 (percentil 100), 5636=180.00 (percentil 97), 5657=250.00 (percentil 98), 5678=300.00 (percentil 100), 5712=180.00 (percentil 97), 5727=250.00 (percentil 98), 5732=300.00 (percentil 100), 5739=180.00 (percentil 97), 5767=180.00 (percentil 97), 5840=250.00 (percentil 98), 5851=250.00 (percentil 98), 5869=180.00 (percentil 97), 5881=180.00 (percentil 97), 5952=300.00 (percentil 100), 6026=300.00 (percentil 100), 6039=250.00 (percentil 98), 6079=250.00 (percentil 98), 6105=180.00 (percentil 97), 6151=180.00 (percentil 97), 6177=180.00 (percentil 97), 6203=300.00 (percentil 100), 6231=250.00 (percentil 98), 6306=250.00 (percentil 98), 6317=250.00 (percentil 98), 6320=300.00 (percentil 100), 6342=300.00 (percentil 100), 6356=180.00 (percentil 97), 6392=300.00 (percentil 100), 6401=180.00 (percentil 97), 6460=300.00 (percentil 100), 6461=180.00 (percentil 97), 6476=300.00 (percentil 100), 6488=180.00 (percentil 97), 6490=250.00 (percentil 98), 6552=300.00 (percentil 100), 6565=250.00 (percentil 98), 6572=250.00 (percentil 98), 6614=300.00 (percentil 100), 6633=180.00 (percentil 97), 6663=250.00 (percentil 98), 6680=250.00 (percentil 98), 6683=180.00 (percentil 97), 6695=300.00 (percentil 100), 6700=300.00 (percentil 100), 6721=250.00 (percentil 98), 6763=300.00 (percentil 100), 6771=180.00 (percentil 97), 6774=180.00 (percentil 97), 6801=180.00 (percentil 97), 6803=300.00 (percentil 100), 6807=300.00 (percentil 100), 6915=180.00 (percentil 97), 6946=300.00 (percentil 100), 6950=250.00 (percentil 98), 6951=180.00 (percentil 97), 6964=300.00 (percentil 100), 7037=180.00 (percentil 97), 7060=300.00 (percentil 100), 7118=180.00 (percentil 97), 7125=300.00 (percentil 100), 7137=250.00 (percentil 98), 7141=250.00 (percentil 98), 7151=250.00 (percentil 98), 7204=180.00 (percentil 97), 7206=300.00 (percentil 100), 7227=300.00 (percentil 100), 7232=250.00 (percentil 98), 7280=180.00 (percentil 97), 7354=180.00 (percentil 97), 7383=180.00 (percentil 97), 7403=300.00 (percentil 100), 7421=180.00 (percentil 97), 7447=180.00 (percentil 97), 7479=180.00 (percentil 97), 7485=300.00 (percentil 100), 7533=250.00 (percentil 98), 7544=300.00 (percentil 100), 7606=250.00 (percentil 98), 7657=300.00 (percentil 100), 7659=250.00 (percentil 98), 7671=300.00 (percentil 100), 7739=300.00 (percentil 100), 7760=300.00 (percentil 100), 7764=250.00 (percentil 98), 7769=300.00 (percentil 100), 7783=250.00 (percentil 98), 7791=250.00 (percentil 98), 7871=300.00 (percentil 100), 7886=250.00 (percentil 98), 7922=180.00 (percentil 97), 7932=180.00 (percentil 97), 7948=180.00 (percentil 97), 8019=300.00 (percentil 100), 8080=300.00 (percentil 100), 8097=250.00 (percentil 98), 8099=180.00 (percentil 97), 8101=180.00 (percentil 97), 8174=300.00 (percentil 100), 8193=300.00 (percentil 100), 8197=180.00 (percentil 97), 8198=250.00 (percentil 98), 8258=250.00 (percentil 98), 8277=300.00 (percentil 100), 8280=300.00 (percentil 100), 8286=300.00 (percentil 100), 8288=250.00 (percentil 98), 8294=300.00 (percentil 100), 8313=250.00 (percentil 98), 8320=250.00 (percentil 98), 8353=300.00 (percentil 100), 8361=300.00 (percentil 100), 8379=180.00 (percentil 97), 8398=300.00 (percentil 100), 8404=300.00 (percentil 100), 8422=250.00 (percentil 98), 8446=250.00 (percentil 98), 8464=180.00 (percentil 97), 8475=250.00 (percentil 98), 8489=250.00 (percentil 98), 8591=250.00 (percentil 98), 8611=250.00 (percentil 98), 8620=180.00 (percentil 97), 8623=300.00 (percentil 100), 8636=250.00 (percentil 98), 8647=250.00 (percentil 98), 8680=250.00 (percentil 98), 8681=180.00 (percentil 97), 8699=250.00 (percentil 98), 8733=250.00 (percentil 98), 8749=180.00 (percentil 97), 8765=300.00 (percentil 100), 8768=180.00 (percentil 97), 8775=180.00 (percentil 97), 8813=300.00 (percentil 100), 8847=180.00 (percentil 97), 8858=180.00 (percentil 97), 8890=250.00 (percentil 98), 8904=250.00 (percentil 98). Se conserva. |
| R23 | venta | reportar | 253 | 4227, 5297, 3938, 2542, 2907, 3073, 5812, 4338, 1775, 434 … | Total distinto de la suma neta del detalle; no se corrige. |

## Entradas

| Archivo | Filas | SHA-256 |
| --- | ---: | --- |
| practica/sucursal.csv | 4 | `194f5f458c0a9f30…` |
| practica/cliente.csv | 124 | `b044e9616aae4db5…` |
| practica/producto.csv | 20 | `63d9e89a6b22ea85…` |
| practica/venta.csv | 6160 | `512dcd27b442b6c5…` |
| practica/detalle_venta.csv | 8942 | `5bb467d0efb3f158…` |

Las corregidas están incluidas en conservadas; filas_entrada = conservadas + descartadas + cuarentena.
