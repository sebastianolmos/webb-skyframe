"""Build a real exposure preview and the original visual eligibility metrics."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
from astropy.coordinates import SkyCoord, get_body_barycentric
from astropy.io import fits
from astropy.time import Time
from PIL import Image


def leer_exposicion(ruta: Path, uri: str) -> tuple[Image.Image, dict[str, Any]]:
    """Create the same contrast preview and quality metrics used by the collector."""
    ruta = Path(ruta)
    with fits.open(ruta, memmap=False) as hdus:
        ciencia = hdus["SCI"]
        cab = hdus[0].header.copy()
        cab.update(ciencia.header)

        tipo = cab.get("EXP_TYPE")
        if tipo != "NRC_IMAGE":
            raise ValueError(f"EXP_TYPE={tipo!r}; se requiere NRC_IMAGE.")

        xyz_webb = np.array([
            float(cab["JWST_X"]),
            float(cab["JWST_Y"]),
            float(cab["JWST_Z"]),
        ])
        ra = float(cab["RA_REF"])
        dec = float(cab["DEC_REF"])
        if (
            not np.isfinite(xyz_webb).all()
            or not np.any(xyz_webb)
            or not (0 <= ra < 360 and -90 <= dec <= 90)
        ):
            raise ValueError("La posición o el apuntado no son utilizables.")

        inicio = Time(float(cab["EXPSTART"]), format="mjd", scale="utc")
        fin = Time(float(cab["EXPEND"]), format="mjd", scale="utc")
        medio = inicio + (fin - inicio) / 2
        xyz_tierra = get_body_barycentric("earth", medio).xyz.to_value(u.km)
        xyz_desde_tierra = xyz_webb - xyz_tierra
        cielo = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")

        datos = np.array(ciencia.data, dtype=np.float32, copy=True)
        if datos.ndim != 2:
            raise ValueError("La imagen no tiene dos dimensiones.")

        validos = np.isfinite(datos)
        if "DQ" in hdus:
            validos &= (hdus["DQ"].data & 1) == 0
        if validos.sum() < 100:
            raise ValueError("Muy pocos píxeles válidos.")

        p10, p80 = np.percentile(datos[validos], [10, 80])
        es_fondo = validos & (datos >= p10) & (datos <= p80)
        fondo = np.ma.array(datos, mask=~es_fondo)

        def dispersion_robusta(valores: np.ma.MaskedArray) -> float:
            centro = np.ma.median(valores)
            return float(np.ma.median(np.ma.abs(valores - centro)))

        dispersion_fondo = dispersion_robusta(fondo)

        def puntuacion_franjas(eje: int) -> float | None:
            if dispersion_fondo == 0:
                return None
            perfil = np.ma.median(fondo, axis=eje)
            return round(dispersion_robusta(perfil) / dispersion_fondo, 4)

        def salto_entre_vecinas(eje: int) -> float | None:
            if dispersion_fondo == 0:
                return None
            perfil = np.ma.median(fondo, axis=eje)
            saltos = np.ma.abs(np.ma.diff(perfil)).compressed()
            if saltos.size == 0:
                return None
            return round(float(np.median(saltos)) / dispersion_fondo, 4)

        metricas_visuales: dict[str, Any] = {
            "fraccion_pixeles_validos": round(float(validos.mean()), 4),
            "variacion_entre_filas": puntuacion_franjas(eje=1),
            "variacion_entre_columnas": puntuacion_franjas(eje=0),
            "salto_entre_filas_vecinas": salto_entre_vecinas(eje=1),
            "salto_entre_columnas_vecinas": salto_entre_vecinas(eje=0),
        }

        bajo, alto = np.percentile(datos[validos], [1, 99.7])
        if not alto > bajo:
            raise ValueError("La imagen carece de contraste suficiente.")
        datos[~validos] = bajo
        nivel = np.clip((datos - bajo) / (alto - bajo), 0, 1)
        nivel = np.arcsinh(10 * nivel) / math.asinh(10)
        pixeles_png = np.uint8(255 * nivel)
        imagen = Image.fromarray(pixeles_png)

        pixeles_fondo = pixeles_png[es_fondo]
        metricas_visuales["brillo_mediano_fondo_png"] = (
            round(float(np.median(pixeles_fondo)), 1) if pixeles_fondo.size else None
        )
        salto_filas = metricas_visuales["salto_entre_filas_vecinas"]
        salto_columnas = metricas_visuales["salto_entre_columnas_vecinas"]
        salto_total = None
        if salto_filas is not None and salto_columnas is not None:
            salto_total = round(salto_filas + salto_columnas, 4)
        metricas_visuales["salto_total"] = salto_total
        metricas_visuales["revisar_por_franjas"] = (
            salto_total >= 0.19 if salto_total is not None else None
        )

        info: dict[str, Any] = {
            "archivo": ruta.name,
            "uri_mast": uri,
            "telescopio": cab["TELESCOP"],
            "instrumento": cab["INSTRUME"],
            "detector": cab.get("DETECTOR"),
            "filtro": cab.get("FILTER"),
            "pupila": cab.get("PUPIL"),
            "objetivo_catalogado": cab.get("TARGNAME"),
            "programa": cab.get("PROGRAM"),
            "exposicion_inicio_utc": inicio.isot,
            "exposicion_fin_utc": fin.isot,
            "instante_medio_usado_utc": medio.isot,
            "posicion_webb": {
                "xyz_baricentrico_km_del_fits": xyz_webb.tolist(),
                "marco_de_efemerides_del_fits": cab.get("REFFRAME"),
                "epoca_de_efemerides_mjd_del_fits": cab.get("EPH_TIME"),
                "tipo_de_efemerides_del_fits": cab.get("EPH_TYPE"),
                "xyz_desde_centro_tierra_km_aprox": xyz_desde_tierra.tolist(),
                "distancia_al_centro_tierra_km_aprox": round(
                    float(np.linalg.norm(xyz_desde_tierra))
                ),
            },
            "apuntado_punto_de_referencia": {
                "ascension_recta_grados": ra,
                "declinacion_grados": dec,
                "coordenadas_legibles": cielo.to_string("hmsdms", precision=1),
                "constelacion": cielo.get_constellation(),
            },
            "metricas_visuales": metricas_visuales,
        }

    return imagen, info
