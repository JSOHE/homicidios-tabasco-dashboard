from __future__ import annotations

from pathlib import Path
import re
import unicodedata

import pandas as pd
from monitor_tendencias import meses_del_archivo

from config_actualizacion import (
    detectar_meses_disponibles,
    leer_csv_robusto,
    normalizar_columnas_sesnsp,
    seleccionar_csv_municipal_mas_reciente,
)


BASE_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = BASE_DIR / "data" / "raw"
ANALYTIC_DIR = BASE_DIR / "outputs" / "tables" / "analiticas"

ANALYTIC_DIR.mkdir(parents=True, exist_ok=True)

CONAPO_URL = (
    "https://repodatos.atdt.gob.mx/CONAPO/proyecciones/"
    "00_Pob_Mitad_1950_2070.csv"
)

CONAPO_LOCAL = RAW_DIR / "conapo_poblacion_mitad_1950_2070.csv"


def normalizar_texto(valor) -> str:
    if pd.isna(valor):
        return ""

    texto = str(valor).strip().lower()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(
        c for c in texto
        if not unicodedata.combining(c)
    )
    texto = re.sub(r"\\s+", " ", texto)
    return texto


def normalizar_entidad(valor) -> str:
    texto = normalizar_texto(valor)

    equivalencias = {
        "estado de mexico": "mexico",
        "edomex": "mexico",
        "veracruz": "veracruz de ignacio de la llave",
        "michoacan": "michoacan de ocampo",
        "coahuila": "coahuila de zaragoza",
    }

    return equivalencias.get(texto, texto)


def encontrar_columna(df: pd.DataFrame, candidatos: list[str]) -> str:
    columnas_norm = {
        normalizar_texto(columna): columna
        for columna in df.columns
    }

    for candidato in candidatos:
        candidato_norm = normalizar_texto(candidato)

        if candidato_norm in columnas_norm:
            return columnas_norm[candidato_norm]

    for candidato in candidatos:
        candidato_norm = normalizar_texto(candidato)

        for columna_norm, columna_original in columnas_norm.items():
            if candidato_norm in columna_norm:
                return columna_original

    raise ValueError(
        "No encontré ninguna de estas columnas: "
        + ", ".join(candidatos)
    )


def encontrar_columna_opcional(
    df: pd.DataFrame,
    candidatos: list[str],
) -> str | None:
    try:
        return encontrar_columna(df, candidatos)
    except ValueError:
        return None


def leer_conapo() -> pd.DataFrame:
    candidatos_locales = [
        CONAPO_LOCAL,
        *RAW_DIR.glob("*Pob_Mitad*1950*2070*.csv"),
        *RAW_DIR.glob("*pob*mitad*.csv"),
        *RAW_DIR.glob("*conapo*poblacion*.csv"),
    ]

    for ruta in candidatos_locales:
        if ruta.exists():
            print("\\nPoblación CONAPO encontrada localmente:")
            print(ruta)
            return leer_csv_robusto(ruta)

    print("\\nNo encontré archivo local de población CONAPO.")
    print("Intentaré descargar la base oficial de población a mitad de año.")
    print(CONAPO_URL)

    try:
        df = pd.read_csv(
            CONAPO_URL,
            low_memory=False,
        )
    except Exception as exc:
        raise RuntimeError(
            "No fue posible descargar la base de población de CONAPO. "
            "Descarga manualmente la base 'Población a mitad de año, "
            "1950-2070' de datos.gob.mx y guárdala en data/raw con "
            "un nombre como conapo_poblacion_mitad_1950_2070.csv. "
            f"Error original: {exc}"
        ) from exc

    CONAPO_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(
        CONAPO_LOCAL,
        index=False,
        encoding="utf-8-sig",
    )

    print("\\nBase CONAPO descargada y guardada en:")
    print(CONAPO_LOCAL)

    return df


def preparar_poblacion_2026(entidades_sesnsp: pd.Series) -> pd.DataFrame:
    poblacion = leer_conapo().copy()

    columna_anio = encontrar_columna(
        poblacion,
        [
            "Año",
            "Anio",
            "ANIO",
            "Year",
        ],
    )

    columna_entidad = encontrar_columna(
        poblacion,
        [
            "Entidad",
            "Entidad federativa",
            "Nombre entidad",
            "Nom_Ent",
            "NOM_ENT",
        ],
    )

    columna_poblacion = encontrar_columna(
        poblacion,
        [
            "Población",
            "Poblacion",
            "POBLACION",
            "Pob",
            "Valor",
        ],
    )

    columna_sexo = encontrar_columna_opcional(
        poblacion,
        [
            "Sexo",
            "SEXO",
        ],
    )

    columna_edad = encontrar_columna_opcional(
        poblacion,
        [
            "Edad",
            "EDAD",
            "Grupo de edad",
        ],
    )

    poblacion[columna_anio] = pd.to_numeric(
        poblacion[columna_anio],
        errors="coerce",
    )

    poblacion[columna_poblacion] = pd.to_numeric(
        poblacion[columna_poblacion],
        errors="coerce",
    )

    poblacion = poblacion[
        poblacion[columna_anio].eq(2026)
    ].copy()

    if poblacion.empty:
        raise ValueError(
            "La base de población CONAPO no contiene el año 2026."
        )

    if columna_sexo:
        sexo_norm = poblacion[columna_sexo].apply(normalizar_texto)
        valores_total = {
            "total",
            "ambos",
            "ambos sexos",
            "hombres y mujeres",
        }

        if sexo_norm.isin(valores_total).any():
            poblacion = poblacion[
                sexo_norm.isin(valores_total)
            ].copy()

    if columna_edad:
        edad_norm = poblacion[columna_edad].apply(normalizar_texto)
        valores_total_edad = {
            "total",
            "todas",
            "todas las edades",
        }

        if edad_norm.isin(valores_total_edad).any():
            poblacion = poblacion[
                edad_norm.isin(valores_total_edad)
            ].copy()

    poblacion["_entidad_norm"] = poblacion[columna_entidad].apply(
        normalizar_entidad
    )

    poblacion_2026 = (
        poblacion
        .groupby("_entidad_norm", as_index=False)[columna_poblacion]
        .sum()
        .rename(
            columns={
                columna_poblacion: "poblacion_conapo_2026"
            }
        )
    )

    entidades_requeridas = (
        entidades_sesnsp
        .dropna()
        .astype(str)
        .map(normalizar_entidad)
        .unique()
        .tolist()
    )

    faltantes = sorted(
        set(entidades_requeridas)
        - set(poblacion_2026["_entidad_norm"])
    )

    if faltantes:
        raise ValueError(
            "No pude empatar población CONAPO para estas entidades: "
            + ", ".join(faltantes)
        )

    return poblacion_2026


def calcular_homicidio_doloso_nacional() -> pd.DataFrame:
    archivo = seleccionar_csv_municipal_mas_reciente(
        RAW_DIR,
        anio=2026,
    )

    print("\\nArchivo RNID seleccionado para análisis nacional:")
    print(archivo)

    df = leer_csv_robusto(archivo)
    df = normalizar_columnas_sesnsp(df)

    meses_disponibles = meses_del_archivo(archivo, df)

    print("\\nMeses detectados:")
    print(meses_disponibles)

    filtro = (
        df["Tipo de delito"]
        .astype(str)
        .str.strip()
        .eq("Homicidio")
        &
        df["Subtipo de delito"]
        .astype(str)
        .str.strip()
        .eq("Homicidio doloso")
    )

    homicidio = df.loc[
        filtro,
        ["Entidad", *meses_disponibles],
    ].copy()

    for mes in meses_disponibles:
        homicidio[mes] = pd.to_numeric(
            homicidio[mes],
            errors="coerce",
        ).fillna(0)

    entidad = (
        homicidio
        .groupby("Entidad", as_index=False)[meses_disponibles]
        .sum()
    )

    entidad["total_homicidio_doloso"] = entidad[
        meses_disponibles
    ].sum(axis=1)

    total_nacional = entidad["total_homicidio_doloso"].sum()

    if total_nacional <= 0:
        raise ValueError(
            "No se detectaron homicidios dolosos en el periodo."
        )

    entidad = entidad.sort_values(
        "total_homicidio_doloso",
        ascending=False,
    ).reset_index(drop=True)

    entidad["porcentaje_nacional"] = (
        entidad["total_homicidio_doloso"]
        / total_nacional
        * 100
    )

    entidad["porcentaje_acumulado"] = (
        entidad["porcentaje_nacional"]
        .cumsum()
    )

    n_entidades_50 = int(
        (entidad["total_homicidio_doloso"].cumsum() * 2 <= total_nacional).sum() + 1
    )

    casos_top_50 = entidad.loc[
        : n_entidades_50 - 1,
        "total_homicidio_doloso",
    ].sum()

    porcentaje_top_50 = casos_top_50 / total_nacional * 100

    entidad["grupo_50_mas"] = False
    entidad.loc[
        : n_entidades_50 - 1,
        "grupo_50_mas",
    ] = True

    poblacion_2026 = preparar_poblacion_2026(
        entidad["Entidad"]
    )

    entidad["_entidad_norm"] = entidad["Entidad"].apply(
        normalizar_entidad
    )

    entidad = entidad.merge(
        poblacion_2026,
        on="_entidad_norm",
        how="left",
    )

    from monitor_tendencias import poblacion_valida
    if not poblacion_valida(entidad):
        raise ValueError("La población CONAPO no corresponde a totales estatales plausibles. No publiques las tasas; verifica edades y sexos.")

    entidad["tasa_100k"] = (
        entidad["total_homicidio_doloso"]
        / entidad["poblacion_conapo_2026"]
        * 100000
    )

    promedio_total = entidad["total_homicidio_doloso"].mean()
    promedio_tasa = total_nacional / entidad["poblacion_conapo_2026"].sum() * 100000

    entidad["promedio_nacional_total"] = promedio_total
    entidad["promedio_nacional_tasa"] = promedio_tasa
    entidad["sobre_promedio_total"] = (
        entidad["total_homicidio_doloso"] > promedio_total
    )
    entidad["sobre_promedio_tasa"] = (
        entidad["tasa_100k"] > promedio_tasa
    )

    entidad["posicion_total"] = (
        entidad["total_homicidio_doloso"]
        .rank(method="first", ascending=False)
        .astype(int)
    )

    entidad["posicion_tasa"] = (
        entidad["tasa_100k"]
        .rank(method="first", ascending=False)
        .astype(int)
    )

    entidad["total_nacional"] = total_nacional
    entidad["n_entidades_50"] = n_entidades_50
    entidad["casos_top_50"] = casos_top_50
    entidad["porcentaje_top_50"] = porcentaje_top_50

    entidad["periodo"] = f"Enero - {meses_disponibles[-1]} 2026"
    entidad["ultimo_mes"] = meses_disponibles[-1]
    entidad["fuente_poblacion"] = (
        "CONAPO, Proyecciones de población 2020-2070, "
        "población a mitad de año 2026"
    )

    columnas = [
        "Entidad",
        *meses_disponibles,
        "total_homicidio_doloso",
        "porcentaje_nacional",
        "porcentaje_acumulado",
        "grupo_50_mas",
        "poblacion_conapo_2026",
        "tasa_100k",
        "promedio_nacional_total",
        "promedio_nacional_tasa",
        "sobre_promedio_total",
        "sobre_promedio_tasa",
        "posicion_total",
        "posicion_tasa",
        "total_nacional",
        "n_entidades_50",
        "casos_top_50",
        "porcentaje_top_50",
        "periodo",
        "ultimo_mes",
        "fuente_poblacion",
    ]

    return entidad[columnas]


def main() -> None:
    tabla = calcular_homicidio_doloso_nacional()

    salida = (
        ANALYTIC_DIR
        / "13_nacional_homicidio_doloso_entidad.csv"
    )

    tabla.to_csv(
        salida,
        index=False,
        encoding="utf-8-sig",
    )

    print("\\nTabla nacional generada:")
    print(salida)

    print("\\nResumen:")
    print(
        tabla[
            [
                "Entidad",
                "total_homicidio_doloso",
                "porcentaje_nacional",
                "tasa_100k",
                "grupo_50_mas",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    tabasco = tabla[
        tabla["Entidad"].astype(str).eq("Tabasco")
    ]

    if not tabasco.empty:
        fila = tabasco.iloc[0]
        print("\\nTabasco:")
        print(
            f"Total: {fila['total_homicidio_doloso']:.0f}; "
            f"Tasa: {fila['tasa_100k']:.2f}; "
            f"Posición total: {fila['posicion_total']}; "
            f"Posición tasa: {fila['posicion_tasa']}"
        )


if __name__ == "__main__":
    main()
