# 🌾 Simulador Comercial Agropecuario & Back Office Granario

Aplicación web desarrollada en **Python y Streamlit** por **Villalba Musso Agustín Ayrton** para el análisis operativo, comercial, impositivo y logístico del mercado granario argentino.

## Módulos Principales
1. **Liquidación Primaria de Granos (LPG) & Back Office:** Cálculo de retenciones según scoring **SISA**, IVA (10,5% granos / 21% deducciones), tarifa escalonada de flete, bonificaciones/rebajas por grado de Cámara Arbitral, operaciones *A Fijar* con anticipo financiero y exportación a CSV/PDF.
2. **Paridad de Exportación & Molienda (FOB vs. FAS Teórico):** Lectura de Precios FOB Oficiales (SAGyP) y Pizarra CAC Rosario en vivo para calcular capacidad teórica de pago en exportación directa y *Crush Margin* de industria aceitera.
3. **Estrategia Comercial (Disponible vs. Futuro A3 / Matba Rofex):** Evaluación financiera de pase (*carry*), tasa de oportunidad y costos de almacenaje.
4. **Logística Portuaria (CPE & Control de Cupos):** Gestión de arribos, estado de Cartas de Porte Electrónicas, cumplimiento de cupos, tolerancia de balanza (0,20%) y reporte PDF.

## Tecnologías Utilizadas
* **Python** (Pandas, Requests, BeautifulSoup4, FPDF2)
* **Streamlit** (Interfaz interactiva y visualización de datos)
* **Fuentes de Datos Públicos:** Cámara Arbitral de Cereales de Rosario (CAC), Datos Abiertos Agroindustria (SAGyP) y DolarAPI.