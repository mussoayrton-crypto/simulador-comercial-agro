import io
import re
import streamlit as st
import pandas as pd
import requests
from bs4 import BeautifulSoup
from datetime import datetime
from fpdf import FPDF

st.set_page_config(
    page_title="Simulador Comercial Agropecuario | Villalba Musso Agustín Ayrton",
    page_icon="🌾",
    layout="wide"
)


# --- FORMATEO Y PARSEO NUMÉRICO ESTILO ARGENTINA (1.234,56) ---
def fmt_ar(valor, decimales=2):
    txt = f"{valor:,.{decimales}f}"
    return txt.replace(",", "X").replace(".", ",").replace("X", ".")


def parse_ar(texto, fallback):
    try:
        limpio = str(texto).replace("$", "").replace("USD", "").replace(" ", "").strip()
        if "," in limpio:
            limpio = limpio.replace(".", "").replace(",", ".")
        else:
            if limpio.count(".") >= 1 and len(limpio.split(".")[-1]) == 3:
                limpio = limpio.replace(".", "")
        val = float(limpio)
        return val if val >= 0 else fallback
    except Exception:
        return fallback


# --- OBTENCIÓN DE DATOS DE MERCADO EN VIVO (PIZARRA CAC + TC BNA + FOB OFICIAL SAGyP) ---
@st.cache_data(ttl=1800)
def obtener_datos_mercado():
    datos = {
        "tc_bna": 1608.0,
        "pizarra_ars": {
            "Soja": 580000.0,
            "Maíz": 276600.0,
            "Trigo": 299100.0,
            "Girasol": 723600.0,
            "Sorgo": 297480.0
        },
        "condicion_pizarra": {
            "Soja": "Pizarra Firme",
            "Maíz": "S/C - Estimativo (E)",
            "Trigo": "Pizarra Firme",
            "Girasol": "S/C - Estimativo (E)",
            "Sorgo": "S/C - Estimativo (E)"
        },
        "fob_usd": {
            "Poroto de Soja": 485.0,
            "Aceite de Soja": 980.0,
            "Harina de Soja": 345.0,
            "Maíz": 215.0,
            "Trigo Pan": 240.0
        },
        "dolar_live": False,
        "pizarra_live": False,
        "fob_live": False,
        "fecha_pizarra": "Referencia",
        "fecha_fob": "Referencia"
    }

    headers = {"User-Agent": "Mozilla/5.0"}

    # 1. Dólar Oficial en vivo (respaldo si no levanta el TC Divisa de la CAC)
    try:
        resp_usd = requests.get("https://dolarapi.com/v1/dolares/oficial", timeout=5)
        if resp_usd.status_code == 200:
            valor_venta = resp_usd.json().get("venta")
            if valor_venta:
                datos["tc_bna"] = float(valor_venta)
                datos["dolar_live"] = True
    except Exception:
        pass

    # 2. Lectura de Pizarra CAC Rosario + TC BNA Divisas
    try:
        resp_cac = requests.get("https://www.cac.bcr.com.ar/es/precios-de-pizarra", headers=headers, timeout=8)
        if resp_cac.status_code == 200:
            soup = BeautifulSoup(resp_cac.text, "html.parser")
            texto_completo = " ".join(soup.get_text(" ", strip=True).split())

            m_fecha = re.search(r"Precios Pizarra del d[ií]a\s+(\d{2}/\d{2}/\d{4})", texto_completo)
            if m_fecha:
                datos["fecha_pizarra"] = m_fecha.group(1)

            m_tc = re.search(r"TC BNA Divisas.*?:\s*\$\s*([\d\.]+,\d{2})", texto_completo)
            if m_tc:
                tc_str = m_tc.group(1).replace(".", "").replace(",", ".")
                datos["tc_bna"] = float(tc_str)
                datos["dolar_live"] = True

            patrones = {
                "Trigo": r"TRIGO\s+(S/C\s*\(E\)\s*)?\$\s*([\d\.]+,\d{2})",
                "Maíz": r"MA[ÍI]Z\s+(S/C\s*\(E\)\s*)?\$\s*([\d\.]+,\d{2})",
                "Girasol": r"GIRASOL\s+(S/C\s*\(E\)\s*)?\$\s*([\d\.]+,\d{2})",
                "Soja": r"SOJA\s+(S/C\s*\(E\)\s*)?\$\s*([\d\.]+,\d{2})",
                "Sorgo": r"SORGO\s+(S/C\s*\(E\)\s*)?\$\s*([\d\.]+,\d{2})",
            }
            encontrados = 0
            for grano, patron in patrones.items():
                m = re.search(patron, texto_completo, re.IGNORECASE)
                if m:
                    es_estimativo = bool(m.group(1))
                    val_str = m.group(2).replace(".", "").replace(",", ".")
                    datos["pizarra_ars"][grano] = float(val_str)
                    datos["condicion_pizarra"][grano] = "S/C - Estimativo (E)" if es_estimativo else "Pizarra Firme"
                    encontrados += 1

            if encontrados > 0:
                datos["pizarra_live"] = True
    except Exception:
        pass

    # 3. Lectura de Precios FOB Oficiales (Datos Abiertos Agroindustria / SAGyP)
    urls_fob = [
        "https://datos.magyp.gob.ar/dataset/8d122f98-8f95-4703-9902-71c8754c935b/resource/3934a54c-1102-40f1-98b5-09c5145d3193/download/precios-fob-oficiales.csv",
        "https://datos.agroindustria.gob.ar/dataset/8d122f98-8f95-4703-9902-71c8754c935b/resource/3934a54c-1102-40f1-98b5-09c5145d3193/download/precios-fob-oficiales.csv"
    ]
    for url_fob in urls_fob:
        try:
            resp_fob = requests.get(url_fob, headers=headers, timeout=8)
            if resp_fob.status_code == 200 and len(resp_fob.text) > 200:
                df_fob = pd.read_csv(io.StringIO(resp_fob.text), sep=None, engine="python")
                cols_lower = {c.lower().strip(): c for c in df_fob.columns}
                col_prod = next((v for k, v in cols_lower.items() if "prod" in k or "grano" in k or "cultivo" in k), None)
                col_precio = next((v for k, v in cols_lower.items() if "precio" in k or "fob" in k or "valor" in k), None)
                col_fecha = next((v for k, v in cols_lower.items() if "fecha" in k), None)

                if col_prod and col_precio:
                    if col_fecha:
                        df_fob = df_fob.sort_values(by=col_fecha, ascending=False)
                        datos["fecha_fob"] = str(df_fob[col_fecha].iloc[0])[:10]

                    mapeo_fob = {
                        "Poroto de Soja": ["soja", "poroto"],
                        "Aceite de Soja": ["aceite de soja", "aceite soja"],
                        "Harina de Soja": ["harina de soja", "pellets de soja", "harina soja"],
                        "Maíz": ["maiz", "maíz"],
                        "Trigo Pan": ["trigo pan", "trigo"]
                    }
                    fob_ok = 0
                    for nombre_app, keywords in mapeo_fob.items():
                        for kw in keywords:
                            sub = df_fob[df_fob[col_prod].astype(str).str.lower().str.contains(kw, na=False)]
                            if nombre_app == "Poroto de Soja":
                                sub = sub[~sub[col_prod].astype(str).str.lower().str.contains("aceite|harina|pellet", na=False)]
                            if not sub.empty:
                                val_raw = str(sub[col_precio].iloc[0]).replace(",", ".")
                                val_num = float(re.sub(r"[^\d\.]", "", val_raw))
                                if 80 <= val_num <= 2500:
                                    datos["fob_usd"][nombre_app] = val_num
                                    fob_ok += 1
                                    break
                    if fob_ok > 0:
                        datos["fob_live"] = True
                        break
        except Exception:
            continue

    return datos


mercado = obtener_datos_mercado()

st.title("🌾 Simulador Comercial Agropecuario & Back Office")
st.markdown(
    "Herramienta integral de gestión granaria: **Liquidación Primaria (LPG / SISA)**, "
    "**Paridad FOB/FAS & Molienda**, **Estrategia Comercial** y **Logística CPE / Cupos**.  \n"
    "**Desarrollado por: Villalba Musso Agustín Ayrton**"
)

# --- BARRA LATERAL: VARIABLES DE MERCADO ---
st.sidebar.header("⚙️ Parámetros de Mercado")

if st.sidebar.button("🔄 Actualizar Cotizaciones", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

if mercado["dolar_live"]:
    st.sidebar.success(f"TC BNA Divisa: $ {fmt_ar(mercado['tc_bna'])}")
else:
    st.sidebar.warning("Dólar en modo offline (valor referencial)")

if mercado["pizarra_live"]:
    st.sidebar.success(f"Pizarra CAC ({mercado['fecha_pizarra']}) en vivo")
else:
    st.sidebar.caption("Pizarra CAC con valores de referencia editables")

if mercado["fob_live"]:
    st.sidebar.success(f"FOB Oficial SAGyP ({mercado['fecha_fob']}) en vivo")
else:
    st.sidebar.caption("FOB Oficial con valores referenciales editables")

tc_txt = st.sidebar.text_input(
    "Tipo de Cambio Divisa BNA (ARS/USD)",
    value=fmt_ar(mercado["tc_bna"])
)
tc_divisa = parse_ar(tc_txt, float(mercado["tc_bna"]))

puerto = st.sidebar.selectbox(
    "Puerto / Zona de Entrega",
    ["Rosario (Up-River)", "San Nicolás", "Ramallo", "Villa Constitución", "Bahía Blanca"]
)
fecha_op = st.sidebar.date_input("Fecha de Operación", datetime.today())

st.sidebar.markdown("---")
st.sidebar.info(
    "**Nota Técnica:** Contempla IVA granos (10,5%), retenciones **SISA**, control de **CPE y Cupos**, "
    "tarifa escalonada de flete, bonificaciones/rebajas de Cámara Arbitral y paridades FOB/FAS."
)
st.sidebar.markdown("---")
st.sidebar.caption("© 2026 **Villalba Musso Agustín Ayrton**  \nPortfolio Agroindustrial & Back Office")

# --- BANNER SUPERIOR: PIZARRA OFICIAL CAC ROSARIO ---
st.markdown(f"#### 📊 Precios Pizarra Cámara Arbitral de Cereales Rosario ({mercado['fecha_pizarra']})")
p_cols = st.columns(5)
for idx, grano_b in enumerate(["Soja", "Maíz", "Trigo", "Girasol", "Sorgo"]):
    val_ars = mercado["pizarra_ars"][grano_b]
    val_usd = val_ars / tc_divisa
    cond_txt = mercado["condicion_pizarra"][grano_b]
    p_cols[idx].metric(
        label=f"{grano_b} ({cond_txt})",
        value=f"$ {fmt_ar(val_ars)}",
        delta=f"USD {fmt_ar(val_usd)} /tn",
        delta_color="off"
    )

st.markdown("---")


# --- FUNCIÓN GENERADORA DE PDF (LIQUIDACIÓN PRIMARIA) ---
def generar_pdf_liquidacion(datos_generales, df_detalle):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 9, "SIMULACION DE LIQUIDACION PRIMARIA DE GRANOS (LPG)", ln=True, align="C")

    pdf.set_font("Arial", "I", 9)
    pdf.cell(0, 5, "Desarrollado por: Villalba Musso Agustin Ayrton | Simulador Back Office Agroindustrial", ln=True, align="C")
    pdf.ln(2)

    pdf.set_font("Arial", "", 10)
    encabezado_op = (
        f"Fecha: {datos_generales['fecha']} | "
        f"Destino: {datos_generales['puerto']} | "
        f"TC BNA: $ {fmt_ar(datos_generales['tc'])}"
    )
    pdf.cell(0, 6, encabezado_op, ln=True, align="C")
    pdf.ln(5)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "1. Datos de la Operacion Comercial", ln=True)
    pdf.set_font("Arial", "", 9)
    pdf.cell(95, 7, f"Cultivo: {datos_generales['cultivo']} ({datos_generales['grado']})", border=1)
    pdf.cell(95, 7, f"Modalidad: {datos_generales['modalidad']}", border=1, ln=True)
    pdf.cell(95, 7, f"Condicion SISA: {datos_generales['sisa']}", border=1)
    pdf.cell(95, 7, f"Flete ({datos_generales['km']} km): $ {fmt_ar(datos_generales['tarifa_flete'])} /tn", border=1, ln=True)
    pdf.cell(95, 7, f"Toneladas Brutas: {fmt_ar(datos_generales['tn_brutas'])} tn", border=1)
    pdf.cell(95, 7, f"Toneladas Netas: {fmt_ar(datos_generales['tn_netas'])} tn", border=1, ln=True)
    pdf.cell(190, 7, f"Precio Base: $ {fmt_ar(datos_generales['precio_base_ars'])} /tn  |  Precio Ajustado Calidad: $ {fmt_ar(datos_generales['precio_ars'])} /tn", border=1, ln=True)
    pdf.ln(5)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "2. Detalle de Liquidacion Comercial e Impositiva", ln=True)
    pdf.set_font("Arial", "B", 9)
    pdf.cell(110, 8, "Concepto", border=1)
    pdf.cell(40, 8, "Monto (ARS)", border=1, align="R")
    pdf.cell(40, 8, "Monto (USD)", border=1, align="R", ln=True)

    pdf.set_font("Arial", "", 9)
    for _, row in df_detalle.iterrows():
        es_total = "NETO A COBRAR" in str(row["Concepto"]) or "SALDO FINAL" in str(row["Concepto"])
        if es_total:
            pdf.set_font("Arial", "B", 9)
        else:
            pdf.set_font("Arial", "", 9)

        concepto_txt = str(row["Concepto"]).encode("latin-1", "replace").decode("latin-1")
        ars_txt = f"$ {fmt_ar(row['Monto (ARS)'])}"
        usd_txt = f"USD {fmt_ar(row['Monto (USD)'])}"

        pdf.cell(110, 7, concepto_txt, border=1)
        pdf.cell(40, 7, ars_txt, border=1, align="R")
        pdf.cell(40, 7, usd_txt, border=1, align="R", ln=True)

    pdf.ln(6)
    pdf.set_font("Arial", "I", 8)
    pdf.multi_cell(
        0,
        5,
        "Documento de simulacion comercial generado por el sistema de Villalba Musso Agustin Ayrton. "
        "Valores sujetos a analisis final de camara arbitral y retenciones vigentes al momento de emision de LPG."
    )
    return bytes(pdf.output())


# --- FUNCIÓN GENERADORA DE PDF (REPORTE LOGÍSTICO CPE & CUPOS) ---
def generar_pdf_logistica(datos_log, df_camiones):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 9, "REPORTE LOGISTICO DE CARTA DE PORTE (CPE) Y CUPOS", ln=True, align="C")

    pdf.set_font("Arial", "I", 9)
    pdf.cell(0, 5, "Desarrollado por: Villalba Musso Agustin Ayrton | Control de Descargas en Puerto", ln=True, align="C")
    pdf.ln(3)

    pdf.set_font("Arial", "", 10)
    pdf.cell(0, 6, f"Fecha: {datos_log['fecha']} | Terminal / Puerto: {datos_log['puerto']} | Cultivo: {datos_log['cultivo']}", ln=True, align="C")
    pdf.ln(5)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "1. Resumen de Cupos y Tolerancia de Balanza", ln=True)
    pdf.set_font("Arial", "", 9)
    pdf.cell(95, 7, f"Codigo de Cupo: {datos_log['cod_cupo']}", border=1)
    pdf.cell(95, 7, f"Estado Cupos: {datos_log['estado_cupo']}", border=1, ln=True)
    pdf.cell(95, 7, f"Cupos Asignados: {datos_log['cupos_asignados']} camiones", border=1)
    pdf.cell(95, 7, f"CPE Descargadas: {datos_log['cpe_descargadas']} camiones", border=1, ln=True)
    pdf.cell(95, 7, f"Peso Procedencia Total: {fmt_ar(datos_log['kg_origen'], 0)} kg", border=1)
    pdf.cell(95, 7, f"Peso Balanza Destino: {fmt_ar(datos_log['kg_destino'], 0)} kg", border=1, ln=True)
    pdf.cell(190, 7, f"Diferencia Balanza: {fmt_ar(datos_log['dif_kg'], 0)} kg ({fmt_ar(datos_log['dif_pct'], 2)}%) - {datos_log['estado_tolerancia']}", border=1, ln=True)
    pdf.ln(5)

    pdf.set_font("Arial", "B", 11)
    pdf.cell(0, 8, "2. Detalle de Cartas de Porte Electronicas (CPE)", ln=True)
    pdf.set_font("Arial", "B", 8)
    pdf.cell(35, 7, "Nro CPE / CTG", border=1)
    pdf.cell(30, 7, "Patente", border=1)
    pdf.cell(30, 7, "Origen (kg)", border=1, align="R")
    pdf.cell(30, 7, "Destino (kg)", border=1, align="R")
    pdf.cell(25, 7, "Dif. (kg)", border=1, align="R")
    pdf.cell(40, 7, "Estado CPE", border=1, ln=True)

    pdf.set_font("Arial", "", 8)
    for _, r in df_camiones.iterrows():
        cpe_txt = str(r["N° CPE / CTG"]).encode("latin-1", "replace").decode("latin-1")
        pat_txt = str(r["Patente"]).encode("latin-1", "replace").decode("latin-1")
        est_txt = str(r["Estado CPE"]).encode("latin-1", "replace").decode("latin-1")
        dif_fila = float(r["Destino (kg)"]) - float(r["Origen (kg)"])

        pdf.cell(35, 6, cpe_txt, border=1)
        pdf.cell(30, 6, pat_txt, border=1)
        pdf.cell(30, 6, fmt_ar(r["Origen (kg)"], 0), border=1, align="R")
        pdf.cell(30, 6, fmt_ar(r["Destino (kg)"], 0), border=1, align="R")
        pdf.cell(25, 6, fmt_ar(dif_fila, 0), border=1, align="R")
        pdf.cell(40, 6, est_txt, border=1, ln=True)

    pdf.ln(6)
    pdf.set_font("Arial", "I", 8)
    pdf.multi_cell(
        0,
        5,
        "Reporte logistico emitido desde el Simulador Agroindustrial de Villalba Musso Agustin Ayrton. "
        "Control de tolerancia comercial de transporte calculado al 0,20% sobre peso procedencia."
    )
    return bytes(pdf.output())


# --- PESTAÑAS PRINCIPALES ---
tab1, tab2, tab3, tab4 = st.tabs([
    "📄 1. Liquidación Primaria & Back Office",
    "🚢 2. Paridad Exportación & Molienda (FOB/FAS)",
    "📈 3. Estrategia Comercial (Hoy vs. Futuro / Pase)",
    "🚛 4. Logística: CPE & Control de Cupos"
])

# ==============================================================================
# PESTAÑA 1: LIQUIDACIÓN PRIMARIA / BACK OFFICE
# ==============================================================================
with tab1:
    st.subheader("Simulador de Liquidación Primaria de Granos (LPG)")

    col_in1, col_in2, col_in3 = st.columns(3)

    with col_in1:
        cultivo = st.selectbox("Grano / Cultivo", ["Soja", "Maíz", "Trigo", "Girasol", "Sorgo"])
        modalidad_negocio = st.selectbox(
            "Modalidad Contractual",
            [
                "Disponible (Precio Hecho)",
                "A Fijar (con Anticipo Financiero)",
                "Forward Cosecha Nueva"
            ]
        )
        toneladas_brutas = st.number_input(
            "Toneladas Brutas Descargadas en Destino (tn)",
            min_value=1.0,
            value=150.0,
            step=10.0
        )
        moneda_precio = st.radio("Moneda de Pizarra / Contrato", ["ARS/tn", "USD/tn"], horizontal=True)

        pizarra_ars_actual = float(mercado["pizarra_ars"][cultivo])
        pizarra_usd_actual = round(pizarra_ars_actual / tc_divisa, 2)

        if moneda_precio == "ARS/tn":
            precio_txt = st.text_input(
                "Precio Pactado / Pizarra Base (ARS/tn)",
                value=fmt_ar(pizarra_ars_actual),
                key=f"precio_ars_{cultivo}_{pizarra_ars_actual}"
            )
            precio_base_ars = parse_ar(precio_txt, pizarra_ars_actual)
            st.success(f"Equivalente Base: **USD {fmt_ar(precio_base_ars / tc_divisa)} /tn**")
        else:
            precio_txt = st.text_input(
                "Precio Pactado / Pizarra Base (USD/tn)",
                value=fmt_ar(pizarra_usd_actual),
                key=f"precio_usd_{cultivo}_{pizarra_usd_actual}"
            )
            precio_usd_tn = parse_ar(precio_txt, pizarra_usd_actual)
            precio_base_ars = precio_usd_tn * tc_divisa
            st.success(f"Equivalente Base: **$ {fmt_ar(precio_base_ars)} /tn**")

    with col_in2:
        estado_sisa = st.selectbox(
            "Scoring SISA del Productor",
            [
                "Estado 1 (Bajo Riesgo)",
                "Estado 2 (Riesgo Medio)",
                "Estado 3 (Alto Riesgo)",
                "Inactivo / No Categorizado"
            ]
        )
        modo_flete = st.radio(
            "Cálculo de Flete",
            ["Automático (Tarifa Ref. por km)", "Manual (ARS/tn)"],
            horizontal=True
        )
        km_flete = st.number_input("Distancia Flete Largo (km)", min_value=0, value=90, step=5)

        if km_flete == 0:
            tarifa_base_catac = 0.0
        elif km_flete <= 50:
            tarifa_base_catac = 9500.0 + (km_flete * 110.0)
        elif km_flete <= 200:
            tarifa_base_catac = 15000.0 + ((km_flete - 50) * 85.0)
        else:
            tarifa_base_catac = 27750.0 + ((km_flete - 200) * 70.0)

        if modo_flete == "Automático (Tarifa Ref. por km)":
            bonif_flete_pct = st.slider(
                "Bonificación / Descuento s/ Tarifa Ref. (%)",
                min_value=0,
                max_value=30,
                value=0,
                step=5
            )
            tarifa_flete_tn = tarifa_base_catac * (1 - bonif_flete_pct / 100.0)
            st.info(f"Tarifa aplicada ({km_flete} km): **$ {fmt_ar(tarifa_flete_tn)} / tn**")
        else:
            bonif_flete_pct = 0
            flete_manual_txt = st.text_input(
                "Tarifa Flete Largo Manual (ARS/tn)",
                value=fmt_ar(tarifa_base_catac)
            )
            tarifa_flete_tn = parse_ar(flete_manual_txt, tarifa_base_catac)

        comision_pct = st.number_input(
            "Comisión Corredora / Acopio (%)",
            min_value=0.0,
            max_value=10.0,
            value=1.0,
            step=0.25
        )

    with col_in3:
        st.markdown("**Condición de Calidad (Cámara Arbitral)**")
        grado_calidad = st.selectbox(
            "Grado / Estándar de Calidad",
            [
                "Grado 2 (Base Estándar - 0%)",
                "Grado 1 (Bonificación +1,0%)",
                "Grado 3 (Rebaja -1,5%)",
                "Fuera de Estándar (Rebaja -3,0%)"
            ]
        )
        mapa_factor_grado = {
            "Grado 2 (Base Estándar - 0%)": 0.0,
            "Grado 1 (Bonificación +1,0%)": 0.01,
            "Grado 3 (Rebaja -1,5%)": -0.015,
            "Fuera de Estándar (Rebaja -3,0%)": -0.03
        }
        factor_calidad = mapa_factor_grado[grado_calidad]

        merma_humedad_pct = st.number_input(
            "Merma por Secada / Humedad (%)",
            min_value=0.0,
            max_value=15.0,
            value=0.0,
            step=0.5
        )
        merma_zaranda_pct = st.number_input(
            "Merma por Zaranda / Cuerpos Extraños (%)",
            min_value=0.0,
            max_value=10.0,
            value=0.0,
            step=0.5
        )
        gasto_paritaria_tn = st.number_input(
            "Gastos Paritaria / Sellados / Análisis (ARS/tn)",
            min_value=0.0,
            value=1200.0,
            step=100.0
        )
        valor_secada_def = 0.0 if (merma_humedad_pct + merma_zaranda_pct) == 0 else 4500.0
        gasto_secada_tn = st.number_input(
            "Tarifa Servicio Secada/Zaranda (ARS/tn bruta)",
            min_value=0.0,
            value=valor_secada_def,
            step=500.0
        )

    # --- BLOQUE FINANCIERO PARA OPERACIONES A FIJAR ---
    es_a_fijar = modalidad_negocio == "A Fijar (con Anticipo Financiero)"
    with st.expander("💳 Condiciones Financieras (Anticipo A Fijar / Plazo)", expanded=es_a_fijar):
        if es_a_fijar:
            c_fin1, c_fin2, c_fin3 = st.columns(3)
            with c_fin1:
                pct_anticipo = st.number_input("Anticipo Cobrado (%)", min_value=0, max_value=95, value=80, step=5)
            with c_fin2:
                dias_fijacion = st.number_input("Días hasta Fijación", min_value=1, max_value=180, value=30, step=5)
            with c_fin3:
                tna_financiacion = st.number_input("Tasa Financ. TNA (%)", min_value=0.0, max_value=150.0, value=38.0, step=1.0)
        else:
            pct_anticipo = 0
            dias_fijacion = 0
            tna_financiacion = 0.0
            st.caption("Disponible / Forward: liquidación directa al 100% sin descuento de anticipo previo.")

    # --- LÓGICA DE CÁLCULO BACK OFFICE ---
    merma_total_pct = merma_humedad_pct + merma_zaranda_pct
    toneladas_merma = toneladas_brutas * (merma_total_pct / 100.0)
    toneladas_netas = toneladas_brutas - toneladas_merma

    precio_ars_tn = precio_base_ars * (1 + factor_calidad)
    importe_bruto = toneladas_netas * precio_ars_tn

    costo_flete = toneladas_brutas * tarifa_flete_tn
    costo_comision = importe_bruto * (comision_pct / 100.0)
    costo_paritaria = toneladas_netas * gasto_paritaria_tn
    costo_acondicionamiento = toneladas_brutas * gasto_secada_tn

    total_deducciones_comerciales = costo_flete + costo_comision + costo_paritaria + costo_acondicionamiento
    iva_deducciones = total_deducciones_comerciales * 0.21
    iva_operacion = importe_bruto * 0.105

    mapa_ret_iva = {
        "Estado 1 (Bajo Riesgo)": 0.05,
        "Estado 2 (Riesgo Medio)": 0.07,
        "Estado 3 (Alto Riesgo)": 0.08,
        "Inactivo / No Categorizado": 0.105
    }
    mapa_ret_ganancias = {
        "Estado 1 (Bajo Riesgo)": 0.02,
        "Estado 2 (Riesgo Medio)": 0.02,
        "Estado 3 (Alto Riesgo)": 0.15,
        "Inactivo / No Categorizado": 0.30
    }

    retencion_iva = importe_bruto * mapa_ret_iva[estado_sisa]
    retencion_ganancias = importe_bruto * mapa_ret_ganancias[estado_sisa]
    total_retenciones = retencion_iva + retencion_ganancias

    neto_operacion_ars = (
        importe_bruto
        + iva_operacion
        - total_deducciones_comerciales
        - iva_deducciones
        - total_retenciones
    )

    monto_anticipo_ars = neto_operacion_ars * (pct_anticipo / 100.0) if es_a_fijar else 0.0
    costo_financiero_anticipo = (
        monto_anticipo_ars * (tna_financiacion / 100.0) * (dias_fijacion / 365.0)
        if es_a_fijar else 0.0
    )
    saldo_final_ars = neto_operacion_ars - monto_anticipo_ars - costo_financiero_anticipo
    saldo_final_usd = saldo_final_ars / tc_divisa
    precio_neto_tn_usd = (neto_operacion_ars / toneladas_brutas) / tc_divisa

    st.markdown("---")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Toneladas Netas",
        f"{fmt_ar(toneladas_netas)} tn",
        f"-{fmt_ar(toneladas_merma)} tn merma" if toneladas_merma > 0 else "Sin merma"
    )
    k2.metric(
        "Bruto c/ Calidad",
        f"$ {fmt_ar(importe_bruto, 0)}",
        f"Precio ajust.: $ {fmt_ar(precio_ars_tn, 0)}/tn"
    )
    k3.metric(
        "Deducciones + Retenciones",
        f"$ {fmt_ar(total_deducciones_comerciales + iva_deducciones + total_retenciones, 0)}"
    )
    k4.metric(
        "Saldo Final a Cobrar" if es_a_fijar else "Neto a Liquidar",
        f"$ {fmt_ar(saldo_final_ars, 0)}",
        f"USD {fmt_ar(saldo_final_usd)} (Neto: USD {fmt_ar(precio_neto_tn_usd)}/tn)"
    )

    col_tab, col_chart = st.columns([1.3, 1])

    with col_tab:
        st.markdown("#### Detalle de Liquidación")
        etiqueta_sisa = f"{estado_sisa.split(' ')[0]} {estado_sisa.split(' ')[1]}"
        filas_liq = [
            {
                "Concepto": f"Importe Bruto ({fmt_ar(toneladas_netas)} tn x ${fmt_ar(precio_ars_tn)})",
                "Monto (ARS)": importe_bruto,
                "Monto (USD)": importe_bruto / tc_divisa
            },
            {
                "Concepto": "IVA Venta Granos (10,5%)",
                "Monto (ARS)": iva_operacion,
                "Monto (USD)": iva_operacion / tc_divisa
            },
            {
                "Concepto": f"Flete Largo ({km_flete} km - ${fmt_ar(tarifa_flete_tn, 0)}/tn)",
                "Monto (ARS)": -costo_flete,
                "Monto (USD)": -costo_flete / tc_divisa
            },
            {
                "Concepto": f"Comisión Comercial ({fmt_ar(comision_pct)}%)",
                "Monto (ARS)": -costo_comision,
                "Monto (USD)": -costo_comision / tc_divisa
            },
            {
                "Concepto": "Paritaria / Análisis / Acondicionamiento",
                "Monto (ARS)": -(costo_paritaria + costo_acondicionamiento),
                "Monto (USD)": -(costo_paritaria + costo_acondicionamiento) / tc_divisa
            },
            {
                "Concepto": "IVA s/ Deducciones Comerciales (21%)",
                "Monto (ARS)": -iva_deducciones,
                "Monto (USD)": -iva_deducciones / tc_divisa
            },
            {
                "Concepto": f"Retención IVA ({fmt_ar(mapa_ret_iva[estado_sisa] * 100, 1)}% - {etiqueta_sisa})",
                "Monto (ARS)": -retencion_iva,
                "Monto (USD)": -retencion_iva / tc_divisa
            },
            {
                "Concepto": f"Retención Ganancias ({mapa_ret_ganancias[estado_sisa] * 100:.0f}%)",
                "Monto (ARS)": -retencion_ganancias,
                "Monto (USD)": -retencion_ganancias / tc_divisa
            },
        ]

        if es_a_fijar:
            filas_liq.extend([
                {
                    "Concepto": f"(-) Anticipo Financiero Cobrado ({pct_anticipo}%)",
                    "Monto (ARS)": -monto_anticipo_ars,
                    "Monto (USD)": -monto_anticipo_ars / tc_divisa
                },
                {
                    "Concepto": f"(-) Interés Financiación ({dias_fijacion} días - TNA {fmt_ar(tna_financiacion, 1)}%)",
                    "Monto (ARS)": -costo_financiero_anticipo,
                    "Monto (USD)": -costo_financiero_anticipo / tc_divisa
                },
                {
                    "Concepto": "SALDO FINAL A COBRAR EN CUENTA",
                    "Monto (ARS)": saldo_final_ars,
                    "Monto (USD)": saldo_final_usd
                }
            ])
        else:
            filas_liq.append({
                "Concepto": "NETO A COBRAR EN CUENTA",
                "Monto (ARS)": saldo_final_ars,
                "Monto (USD)": saldo_final_usd
            })

        df_liq = pd.DataFrame(filas_liq)
        df_liq_mostrar = df_liq.copy()
        df_liq_mostrar["Monto (ARS)"] = df_liq_mostrar["Monto (ARS)"].apply(lambda x: f"$ {fmt_ar(x)}")
        df_liq_mostrar["Monto (USD)"] = df_liq_mostrar["Monto (USD)"].apply(lambda x: f"USD {fmt_ar(x)}")

        st.dataframe(df_liq_mostrar, use_container_width=True, hide_index=True)

        b_col1, b_col2 = st.columns(2)
        with b_col1:
            csv_data = df_liq.to_csv(index=False).encode("utf-8")
            st.download_button(
                label="📥 Descargar CSV",
                data=csv_data,
                file_name=f"Liquidacion_{cultivo}_{puerto.split()[0]}_{fecha_op}.csv",
                mime="text/csv",
                use_container_width=True
            )
        with b_col2:
            datos_pdf = {
                "fecha": str(fecha_op),
                "puerto": puerto,
                "tc": tc_divisa,
                "cultivo": cultivo,
                "grado": grado_calidad.split(" (")[0],
                "modalidad": modalidad_negocio,
                "sisa": estado_sisa,
                "tn_brutas": toneladas_brutas,
                "tn_netas": toneladas_netas,
                "precio_base_ars": precio_base_ars,
                "precio_ars": precio_ars_tn,
                "km": km_flete,
                "tarifa_flete": tarifa_flete_tn
            }
            pdf_bytes = generar_pdf_liquidacion(datos_pdf, df_liq)
            st.download_button(
                label="📄 Descargar Liquidación PDF",
                data=pdf_bytes,
                file_name=f"LPG_{cultivo}_{puerto.split()[0]}_{fecha_op}.pdf",
                mime="application/pdf",
                use_container_width=True
            )

    with col_chart:
        st.markdown("#### Composición del Valor Bruto")
        df_composicion = pd.DataFrame({
            "Rubro": ["Neto Productor", "Gastos Comerciales + IVA", "Retenciones SISA"],
            "Monto (ARS)": [
                max(neto_operacion_ars, 0),
                total_deducciones_comerciales + iva_deducciones,
                total_retenciones
            ]
        }).set_index("Rubro")
        st.bar_chart(df_composicion)

# ==============================================================================
# PESTAÑA 2: PARIDAD EXPORTACIÓN & MOLIENDA (FOB VS. FAS TEÓRICO)
# ==============================================================================
with tab2:
    st.subheader("Capacidad Teórica de Pago: Exportación Directa & Industria (FOB vs. FAS Teórico)")
    st.markdown(
        "El **FAS Teórico** representa el precio máximo al instante que puede pagar el comprador en puerto "
        "a partir del valor FOB internacional descontando retenciones (DEX) y gastos operativos."
    )

    modo_paridad = st.radio(
        "Seleccionar Enfoque de Análisis",
        [
            "🚢 Exportación Directa (Grano sin procesar)",
            "🏭 Industria Aceitera / Crush de Soja (Capacidad de Pago Molienda)"
        ],
        horizontal=True
    )

    fas_soja_usd = round(float(mercado["pizarra_ars"]["Soja"]) / tc_divisa, 2)
    fas_maiz_usd = round(float(mercado["pizarra_ars"]["Maíz"]) / tc_divisa, 2)
    fas_trigo_usd = round(float(mercado["pizarra_ars"]["Trigo"]) / tc_divisa, 2)

    if modo_paridad == "🚢 Exportación Directa (Grano sin procesar)":
        c_exp1, c_exp2, c_exp3 = st.columns(3)

        with c_exp1:
            cultivo_exp = st.selectbox(
                "Complejo Exportador",
                ["Poroto de Soja", "Maíz", "Trigo Pan", "Aceite de Soja", "Harina de Soja"],
                key="exp_cult"
            )

            defaults_fob = {
                "Poroto de Soja": (mercado["fob_usd"]["Poroto de Soja"], 26.0, 14.0, fas_soja_usd),
                "Maíz": (mercado["fob_usd"]["Maíz"], 9.5, 13.0, fas_maiz_usd),
                "Trigo Pan": (mercado["fob_usd"]["Trigo Pan"], 9.5, 13.0, fas_trigo_usd),
                "Aceite de Soja": (mercado["fob_usd"]["Aceite de Soja"], 24.5, 18.0, 720.0),
                "Harina de Soja": (mercado["fob_usd"]["Harina de Soja"], 24.5, 15.0, 245.0)
            }
            fob_def, dex_def, fobb_def, fas_mkt_def = defaults_fob[cultivo_exp]

            precio_fob_txt = st.text_input(
                "Precio FOB Up-River (USD/tn)",
                value=fmt_ar(fob_def),
                key=f"fob_{cultivo_exp}_{fob_def}"
            )
            precio_fob = parse_ar(precio_fob_txt, fob_def)

        with c_exp2:
            alicuota_dex = st.number_input(
                "Derechos de Exportación / DEX (%)",
                min_value=0.0,
                max_value=50.0,
                value=dex_def,
                step=0.5
            )
            gastos_fobbing = st.number_input(
                "Gastos de Fobbing / Elevación (USD/tn)",
                min_value=0.0,
                max_value=50.0,
                value=fobb_def,
                step=0.5
            )

        with c_exp3:
            fas_mkt_txt = st.text_input(
                "Precio FAS Mercado / Pizarra Actual (USD/tn)",
                value=fmt_ar(fas_mkt_def),
                key=f"fas_{cultivo_exp}_{fas_mkt_def}"
            )
            fas_mercado = parse_ar(fas_mkt_txt, fas_mkt_def)

            volumen_embarque = st.number_input(
                "Volumen Buque / Embarque (tn)",
                min_value=1000,
                value=30000,
                step=1000
            )

        monto_dex_usd = precio_fob * (alicuota_dex / 100.0)
        fas_teorico = precio_fob - monto_dex_usd - gastos_fobbing
        margen_exportador_tn = fas_teorico - fas_mercado
        margen_total_buque = margen_exportador_tn * volumen_embarque

        st.markdown("---")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Precio FOB", f"USD {fmt_ar(precio_fob)} /tn")
        m2.metric("DEX + Fobbing", f"- USD {fmt_ar(monto_dex_usd + gastos_fobbing)} /tn", f"DEX: {fmt_ar(alicuota_dex, 1)}%")
        m3.metric("FAS Teórico (Capacidad Pago)", f"USD {fmt_ar(fas_teorico)} /tn")
        m4.metric(
            "Margen Exportación (vs. Mercado)",
            f"USD {fmt_ar(margen_exportador_tn)} /tn",
            delta="Margen Positivo (Compra activa)" if margen_exportador_tn >= 0 else "Contra-margen (Pizarra cara)",
            delta_color="normal" if margen_exportador_tn >= 0 else "inverse"
        )

        col_e_tab, col_e_chart = st.columns([1.2, 1])

        with col_e_tab:
            st.markdown("#### Cascada de Formación del FAS Teórico")
            df_fas = pd.DataFrame([
                {"Etapa": "1. Precio FOB Up-River", "USD/tn": precio_fob, "ARS/tn": precio_fob * tc_divisa},
                {"Etapa": f"2. (-) Derechos de Exportación ({fmt_ar(alicuota_dex, 1)}%)", "USD/tn": -monto_dex_usd, "ARS/tn": -monto_dex_usd * tc_divisa},
                {"Etapa": "3. (-) Gastos de Fobbing / Elevación", "USD/tn": -gastos_fobbing, "ARS/tn": -gastos_fobbing * tc_divisa},
                {"Etapa": "4. (=) FAS Teórico (Capacidad de Pago)", "USD/tn": fas_teorico, "ARS/tn": fas_teorico * tc_divisa},
                {"Etapa": "5. Precio FAS Mercado / Pizarra", "USD/tn": fas_mercado, "ARS/tn": fas_mercado * tc_divisa},
                {"Etapa": "6. Margen Neto Exportador", "USD/tn": margen_exportador_tn, "ARS/tn": margen_exportador_tn * tc_divisa},
            ])
            df_fas_mostrar = df_fas.copy()
            df_fas_mostrar["USD/tn"] = df_fas_mostrar["USD/tn"].apply(lambda x: f"USD {fmt_ar(x)}")
            df_fas_mostrar["ARS/tn"] = df_fas_mostrar["ARS/tn"].apply(lambda x: f"$ {fmt_ar(x, 0)}")

            st.dataframe(df_fas_mostrar, use_container_width=True, hide_index=True)
            st.caption(f"Impacto estimado en un embarque de {fmt_ar(volumen_embarque, 0)} tn: **USD {fmt_ar(margen_total_buque)}**")

        with col_e_chart:
            st.markdown("#### Comparativa: FAS Teórico vs. Mercado")
            df_comp_fas = pd.DataFrame({
                "Referencia": ["Precio FOB", "FAS Teórico", "FAS Mercado"],
                "USD/tn": [precio_fob, fas_teorico, fas_mercado]
            }).set_index("Referencia")
            st.bar_chart(df_comp_fas)

    else:
        st.markdown("#### Cálculo de Capacidad de Pago de Fábrica (Crush Margin Up-River)")
        c_cr1, c_cr2, c_cr3 = st.columns(3)

        with c_cr1:
            fob_aceite_txt = st.text_input(
                "FOB Aceite de Soja (USD/tn)",
                value=fmt_ar(mercado["fob_usd"]["Aceite de Soja"])
            )
            fob_aceite = parse_ar(fob_aceite_txt, mercado["fob_usd"]["Aceite de Soja"])
            rinde_aceite_pct = st.number_input("Rinde Aceite (%)", min_value=10.0, max_value=25.0, value=18.5, step=0.5)

        with c_cr2:
            fob_harina_txt = st.text_input(
                "FOB Harina / Pellets de Soja (USD/tn)",
                value=fmt_ar(mercado["fob_usd"]["Harina de Soja"])
            )
            fob_harina = parse_ar(fob_harina_txt, mercado["fob_usd"]["Harina de Soja"])
            rinde_harina_pct = st.number_input("Rinde Harina (%)", min_value=60.0, max_value=85.0, value=79.0, step=0.5)

        with c_cr3:
            dex_subprod = st.number_input("DEX Subproductos (%)", min_value=0.0, max_value=50.0, value=24.5, step=0.5)
            costo_molienda_fob = st.number_input("Costo Molienda + Fobbing Subprod. (USD/tn poroto)", min_value=0.0, max_value=80.0, value=32.0, step=1.0)

        fas_aceite_tn = fob_aceite * (1 - dex_subprod / 100.0)
        fas_harina_tn = fob_harina * (1 - dex_subprod / 100.0)

        aporte_aceite = fas_aceite_tn * (rinde_aceite_pct / 100.0)
        aporte_harina = fas_harina_tn * (rinde_harina_pct / 100.0)
        fas_teorico_industria = aporte_aceite + aporte_harina - costo_molienda_fob
        margen_crush = fas_teorico_industria - fas_soja_usd

        st.markdown("---")
        cm1, cm2, cm3, cm4 = st.columns(4)
        cm1.metric("Aporte Aceite (neto DEX)", f"USD {fmt_ar(aporte_aceite)} /tn", f"Rinde {fmt_ar(rinde_aceite_pct, 1)}%")
        cm2.metric("Aporte Harina (neto DEX)", f"USD {fmt_ar(aporte_harina)} /tn", f"Rinde {fmt_ar(rinde_harina_pct, 1)}%")
        cm3.metric("FAS Teórico Industria", f"USD {fmt_ar(fas_teorico_industria)} /tn", f"$ {fmt_ar(fas_teorico_industria * tc_divisa, 0)} /tn")
        cm4.metric(
            "Margen de Molienda (Crush)",
            f"USD {fmt_ar(margen_crush)} /tn",
            delta="Crush Positivo (Fábrica compradora)" if margen_crush >= 0 else "Crush Negativo (Pizarra cara)",
            delta_color="normal" if margen_crush >= 0 else "inverse"
        )

# ==============================================================================
# PESTAÑA 3: ESTRATEGIA COMERCIAL (VENDER HOY VS. POSTERGAR / FUTURO A3)
# ==============================================================================
with tab3:
    st.subheader("Comparador de Decisión Comercial: Liquidar Hoy vs. Posición Futura (A3 / Matba Rofex)")
    st.markdown(
        "Evalúa si conviene liquidar la mercadería al precio disponible de hoy e invertir los pesos, "
        "o diferir la venta a una posición futura asumiendo costos de almacenaje/paritaria."
    )

    c_st1, c_st2, c_st3 = st.columns(3)

    with c_st1:
        grano_est = st.selectbox("Grano a Evaluar", ["Soja", "Maíz", "Trigo", "Girasol", "Sorgo"], key="est_grano")
        tn_est = st.number_input("Volumen a Evaluar (tn)", min_value=1.0, value=150.0, step=10.0, key="est_tn")
        precio_hoy_usd = round(float(mercado["pizarra_ars"][grano_est]) / tc_divisa, 2)
        st.info(f"Precio Disponible Hoy: **USD {fmt_ar(precio_hoy_usd)} /tn** ($ {fmt_ar(mercado['pizarra_ars'][grano_est], 0)})")

    with c_st2:
        futuro_txt = st.text_input(
            "Precio Futuro A3 / Matba Rofex (USD/tn)",
            value=fmt_ar(round(precio_hoy_usd * 1.04, 2)),
            key=f"fut_{grano_est}"
        )
        precio_futuro_usd = parse_ar(futuro_txt, precio_hoy_usd * 1.04)
        meses_diferimiento = st.slider("Horizonte de Diferimiento (meses)", min_value=1, max_value=9, value=3)

    with c_st3:
        costo_almacenaje_usd_mes = st.number_input(
            "Costo Almacenaje / Seguro / Merma Silo (USD/tn/mes)",
            min_value=0.0,
            max_value=15.0,
            value=1.8,
            step=0.2
        )
        tasa_colocacion_usd_anual = st.number_input(
            "Costo de Oportunidad / Tasa Financiera USD (% anual)",
            min_value=0.0,
            max_value=30.0,
            value=7.5,
            step=0.5
        )

    ingreso_hoy_total_usd = tn_est * precio_hoy_usd
    rendimiento_financiero_hoy = ingreso_hoy_total_usd * (tasa_colocacion_usd_anual / 100.0) * (meses_diferimiento / 12.0)
    valor_futuro_vendiendo_hoy = ingreso_hoy_total_usd + rendimiento_financiero_hoy

    costo_almacenaje_total = tn_est * costo_almacenaje_usd_mes * meses_diferimiento
    valor_neto_esperando_futuro = (tn_est * precio_futuro_usd) - costo_almacenaje_total

    diferencia_estrategia_usd = valor_neto_esperando_futuro - valor_futuro_vendiendo_hoy
    pase_implicito_pct = ((precio_futuro_usd / precio_hoy_usd) - 1) * 100.0

    st.markdown("---")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Pase (Carry) de Mercado", f"USD {fmt_ar(precio_futuro_usd - precio_hoy_usd)} /tn", f"{fmt_ar(pase_implicito_pct, 1)}% en {meses_diferimiento} meses")
    s2.metric("Alternativa A: Vender Hoy + Tasa", f"USD {fmt_ar(valor_futuro_vendiendo_hoy)}", f"+USD {fmt_ar(rendimiento_financiero_hoy)} interés")
    s3.metric("Alternativa B: Guardar y Vender Futuro", f"USD {fmt_ar(valor_neto_esperando_futuro)}", f"-USD {fmt_ar(costo_almacenaje_total)} almacenaje")
    s4.metric(
        "Resultado Neto de Esperar",
        f"USD {fmt_ar(diferencia_estrategia_usd)}",
        delta="Conviene cubrir en Futuro (Carry positivo)" if diferencia_estrategia_usd >= 0 else "Conviene liquidar Disponible hoy",
        delta_color="normal" if diferencia_estrategia_usd >= 0 else "inverse"
    )

    df_est = pd.DataFrame({
        "Estrategia Comercial": ["A. Liquidar Hoy + Colocación Financiera", "B. Conservar Grano + Cobertura Futuro A3"],
        "Resultado Neto (USD)": [valor_futuro_vendiendo_hoy, valor_neto_esperando_futuro]
    }).set_index("Estrategia Comercial")
    st.bar_chart(df_est)

# ==============================================================================
# PESTAÑA 4: LOGÍSTICA - CARTA DE PORTE ELECTRÓNICA (CPE) Y CONTROL DE CUPOS
# ==============================================================================
with tab4:
    st.subheader("Control Logístico de Descargas: Carta de Porte Electrónica (CPE) & Cupos")
    st.markdown(
        "Gestión operativa de arribos a terminal portuaria/planta: validación de **cupos otorgados**, "
        "estado de **CPE / CTG ante ARCA** y control de **tolerancia de balanza (0,20%)**."
    )

    c_log1, c_log2, c_log3 = st.columns(3)

    with c_log1:
        cultivo_log = st.selectbox("Grano en Descarga", ["Soja", "Maíz", "Trigo", "Girasol", "Sorgo"], key="log_cult")
        codigo_cupo = st.text_input("Código Alfanumérico de Cupo", value="CUP-ROS-2026-841")

    with c_log2:
        cupos_asignados = st.number_input("Cupos Asignados para la Fecha (camiones)", min_value=1, value=5, step=1)
        tolerancia_transporte_pct = st.number_input(
            "Tolerancia Merma Transporte (%)",
            min_value=0.0,
            max_value=2.0,
            value=0.20,
            step=0.05
        )

    with c_log3:
        st.info(
            f"**Terminal Destino:** {puerto}  \n"
            f"**Fecha Operativa:** {fecha_op}  \n"
            "Podés editar directamente cada fila de la tabla de camiones (N° CPE, patente, pesos y estado)."
        )

    st.markdown("#### Registro de Camiones y Cartas de Porte (Editable)")
    df_cpe_inicial = pd.DataFrame([
        {"N° CPE / CTG": "10124589631", "Patente": "AE 452 KL", "Origen (kg)": 30200, "Destino (kg)": 30160, "Estado CPE": "Confirmada en Destino"},
        {"N° CPE / CTG": "10124589632", "Patente": "AF 819 MN", "Origen (kg)": 29850, "Destino (kg)": 29810, "Estado CPE": "Confirmada en Destino"},
        {"N° CPE / CTG": "10124589633", "Patente": "AD 114 PR", "Origen (kg)": 30400, "Destino (kg)": 30320, "Estado CPE": "Confirmada en Destino"},
        {"N° CPE / CTG": "10124589634", "Patente": "AG 203 ST", "Origen (kg)": 30100, "Destino (kg)": 30080, "Estado CPE": "Activa en Tránsito"},
        {"N° CPE / CTG": "10124589635", "Patente": "AE 990 VX", "Origen (kg)": 29950, "Destino (kg)": 29930, "Estado CPE": "Confirmada en Destino"},
    ])

    df_cpe_editado = st.data_editor(
        df_cpe_inicial,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "Estado CPE": st.column_config.SelectboxColumn(
                "Estado CPE",
                options=[
                    "Confirmada en Destino",
                    "Activa en Tránsito",
                    "Desviada / Cambio Destino",
                    "Rechazada por Calidad"
                ],
                required=True
            ),
            "Origen (kg)": st.column_config.NumberColumn("Origen (kg)", min_value=0, step=50),
            "Destino (kg)": st.column_config.NumberColumn("Destino (kg)", min_value=0, step=50),
        }
    )

    cpe_totales = len(df_cpe_editado)
    kg_origen_total = float(df_cpe_editado["Origen (kg)"].sum()) if cpe_totales > 0 else 0.0
    kg_destino_total = float(df_cpe_editado["Destino (kg)"].sum()) if cpe_totales > 0 else 0.0
    dif_kg_total = kg_destino_total - kg_origen_total
    dif_pct_total = (dif_kg_total / kg_origen_total * 100.0) if kg_origen_total > 0 else 0.0

    dentro_tolerancia = abs(dif_pct_total) <= tolerancia_transporte_pct
    estado_tolerancia_txt = f"Dentro de tolerancia ({fmt_ar(tolerancia_transporte_pct)}%)" if dentro_tolerancia else f"Excede tolerancia ({fmt_ar(tolerancia_transporte_pct)}%)"

    if cpe_totales > cupos_asignados:
        estado_cupo_txt = f"Exceso de {cpe_totales - cupos_asignados} camiones sin cupo"
    elif cpe_totales < cupos_asignados:
        estado_cupo_txt = f"Saldo: {cupos_asignados - cpe_totales} cupos disponibles"
    else:
        estado_cupo_txt = "Cupos 100% cumplidos"

    st.markdown("---")
    l1, l2, l3, l4 = st.columns(4)
    l1.metric(
        "Cumplimiento de Cupos",
        f"{cpe_totales} / {cupos_asignados} camiones",
        delta=estado_cupo_txt,
        delta_color="normal" if cpe_totales <= cupos_asignados else "inverse"
    )
    l2.metric(
        "Peso Procedencia Total",
        f"{fmt_ar(kg_origen_total / 1000.0)} tn",
        f"{fmt_ar(kg_origen_total, 0)} kg"
    )
    l3.metric(
        "Peso Balanza Puerto",
        f"{fmt_ar(kg_destino_total / 1000.0)} tn",
        f"{fmt_ar(kg_destino_total, 0)} kg"
    )
    l4.metric(
        "Diferencia Balanza",
        f"{fmt_ar(dif_kg_total, 0)} kg ({fmt_ar(dif_pct_total, 2)}%)",
        delta=estado_tolerancia_txt,
        delta_color="normal" if dentro_tolerancia else "inverse"
    )

    b_log1, b_log2 = st.columns(2)
    with b_log1:
        csv_log = df_cpe_editado.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="📥 Descargar Planilla CPE (CSV)",
            data=csv_log,
            file_name=f"CPE_Cupos_{cultivo_log}_{puerto.split()[0]}_{fecha_op}.csv",
            mime="text/csv",
            use_container_width=True
        )
    with b_log2:
        datos_pdf_log = {
            "fecha": str(fecha_op),
            "puerto": puerto,
            "cultivo": cultivo_log,
            "cod_cupo": codigo_cupo,
            "estado_cupo": estado_cupo_txt,
            "cupos_asignados": cupos_asignados,
            "cpe_descargadas": cpe_totales,
            "kg_origen": kg_origen_total,
            "kg_destino": kg_destino_total,
            "dif_kg": dif_kg_total,
            "dif_pct": dif_pct_total,
            "estado_tolerancia": estado_tolerancia_txt
        }
        pdf_log_bytes = generar_pdf_logistica(datos_pdf_log, df_cpe_editado)
        st.download_button(
            label="📄 Descargar Reporte Logístico PDF",
            data=pdf_log_bytes,
            file_name=f"Logistica_CPE_{cultivo_log}_{puerto.split()[0]}_{fecha_op}.pdf",
            mime="application/pdf",
            use_container_width=True
        )

# --- PIE DE PÁGINA CON AUTORÍA ---
st.markdown("---")
st.markdown(
    "<div style='text-align: center; color: gray; font-size: 0.9em;'>"
    "Desarrollado por <strong>Villalba Musso Agustín Ayrton</strong> — Simulador Comercial Agropecuario & Back Office Granario"
    "</div>",
    unsafe_allow_html=True
)