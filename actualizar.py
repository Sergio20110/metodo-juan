#!/usr/bin/env python3
"""Método Juan: descarga los cierres y refresca la foto en index.html.

Lo ejecuta GitHub Actions cada día laborable a las 22:30 (hora peninsular).
También puedes correrlo a mano:  python actualizar.py
Para añadir un valor, mete su ticker en TICKERS y vuelve a ejecutarlo.
También descarga EUR/USD y USD/CAD para el bloque FX: con ellos la página
deriva el precio medio en CAD de Barrick desde el guardado en $ USA.

Cierre a nulo (corregido en la 2.5): la fuente a veces devuelve la
última vela de EE. UU./Canadá con apertura, máximo, mínimo y volumen
pero el cierre a nulo (así llegó el 22-12-2026 para los 14 valores de
EE. UU./Canadá, mientras Santander y las divisas venían completos).
Descartar esa vela dejaba la foto atrasada un día aunque el cierre sí
venía en la misma respuesta: en meta.regularMarketPrice, con
meta.regularMarketTime a la hora de cierre de esa sesión. Solo se
completa el cierre desde ahí si la fecha de regularMarketTime (en la
zona horaria de la bolsa) coincide con la de la vela y el precio cae
dentro de su rango máximo/mínimo; si no, la vela se descarta y el
valor queda pendiente como hasta ahora. Nunca se inventa un cierre.

Regla de fechas (corregida en la 2.4): la foto tiene una fecha objetivo,
el último cierre completo común que la fuente ya trae. Ningún valor se
presenta como actualizado si su última vela es anterior a esa fecha: se
reintenta la descarga y, si sigue atrasado, se conserva su dato, queda
marcado como pendiente en el bloque SNAPSHOT y la cabecera dice «Foto
incompleta» con la fecha común (la del valor más atrasado), nunca la del
valor más adelantado. Las divisas se toman de la vela de la fecha
objetivo, no de la intradía del día en curso; si solo hubiera una de
otra fecha, viaja marcada como provisional con su fecha.

Variables opcionales para probar o rehacer una foto concreta:
  METODO_JUAN_FECHA_LIMITE=2026-12-22  (no usar velas posteriores)
  METODO_JUAN_ESPERA_S=0               (segundos entre reintentos)
"""
import datetime
import json
import os
import re
import time
import urllib.request
from zoneinfo import ZoneInfo

TICKERS = ["NVDA", "ORCL", "GOOGL", "RKLB", "VST", "SMCI", "MRVL", "INTC",
           "ABX.TO", "SAN.MC", "MSFT", "AVGO", "MA", "AMZN", "PANW"]

DIVISAS = {"eurUsd": "EURUSD=X", "usdCad": "USDCAD=X"}

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

# Reintentos cuando un valor no trae todavía la fecha objetivo: la fuente
# a veces publica unos mercados antes que otros tras el cierre.
RONDAS_REINTENTO = 3
ESPERA_S = float(os.environ.get("METODO_JUAN_ESPERA_S", "20"))


def fecha_limite(ahora=None):
    """Última fecha cuyo cierre ya puede estar completo.

    Wall Street cierra a las 22:00 hora peninsular. Antes de las 22:15
    (o en fin de semana) la sesión de hoy no cuenta como cierre: una
    ejecución manual por la mañana debe quedarse con el cierre de ayer,
    no mezclar la vela intradía europea de hoy con la de ayer de EE. UU.
    """
    forzada = os.environ.get("METODO_JUAN_FECHA_LIMITE")
    if forzada:
        return forzada
    ahora = ahora or datetime.datetime.now(ZoneInfo("Europe/Madrid"))
    dia = ahora.date()
    if dia.weekday() < 5 and ahora.time() < datetime.time(22, 15):
        dia -= datetime.timedelta(days=1)
    while dia.weekday() >= 5:
        dia -= datetime.timedelta(days=1)
    return dia.isoformat()


def descargar(ticker):
    # query2 es el mismo servicio en otro host: si query1 falla o limita
    # la IP del runner, se reintenta ahí antes de dar el valor por caído.
    ultimo_error = None
    for host in ("query1", "query2"):
        url = (f"https://{host}.finance.yahoo.com/v8/finance/chart/"
               f"{ticker}?range=7mo&interval=1d")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                datos = json.load(r)
            return parsear(ticker, datos)
        except Exception as e:
            ultimo_error = e
    raise ultimo_error


def parsear(ticker, datos):
    resultado = datos["chart"]["result"][0]
    meta = resultado["meta"]
    q = resultado["indicators"]["quote"][0]
    # Fecha de cada vela en la zona horaria de su bolsa, no en UTC: el
    # timestamp es la apertura de la sesión (14:30 UTC en Nueva York,
    # 08:00 UTC en Madrid) y en UTC podría caer en otro día natural.
    try:
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
    except Exception:
        tz = datetime.timezone.utc
    # Cierre de la última sesión según la misma respuesta. Solo se usa
    # para completar una vela que venga sin cierre (ver cabecera, 2.5).
    precio_meta = meta.get("regularMarketPrice")
    hora_meta = meta.get("regularMarketTime")
    fecha_meta = (datetime.datetime.fromtimestamp(hora_meta, tz)
                  .strftime("%Y-%m-%d") if hora_meta else None)
    barras = []
    for i, ts in enumerate(resultado["timestamp"]):
        fecha = datetime.datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")
        o, h, l, c, v = (q["open"][i], q["high"][i], q["low"][i],
                         q["close"][i], q["volume"][i])
        if c is None and None not in (o, h, l) \
                and precio_meta is not None and fecha_meta == fecha:
            tolerancia = max(0.01, abs(precio_meta) * 0.001)
            if l - tolerancia <= precio_meta <= h + tolerancia:
                c = precio_meta
                print(f"{ticker}: la vela del {fecha} venía sin cierre; "
                      f"completado con el precio de cierre de la misma "
                      f"fuente (regularMarketPrice {precio_meta}, "
                      f"regularMarketTime del {fecha_meta}).")
        if None in (o, h, l, c):
            continue
        barras.append([fecha, round(o, 4), round(h, 4), round(l, 4),
                       round(c, 4), v])
    barras.sort(key=lambda b: b[0])
    return {
        "name": meta.get("longName") or meta.get("shortName") or ticker,
        "currency": meta.get("currency", "USD"),
        "week52High": meta.get("fiftyTwoWeekHigh"),
        "week52Low": meta.get("fiftyTwoWeekLow"),
        "bars": barras,
    }


def recortar(datos, limite):
    """Quita velas posteriores a la fecha límite (intradía sin cerrar)."""
    datos = dict(datos)
    datos["bars"] = [b for b in datos["bars"] if b[0] <= limite]
    return datos


def ultima_fecha(datos):
    return datos["bars"][-1][0] if datos and datos.get("bars") else ""


def descargar_recortado(ticker, limite):
    datos = recortar(descargar(ticker), limite)
    if not datos["bars"]:
        raise ValueError(f"{ticker}: sin velas hasta el {limite}")
    return datos


def bloque_json(html, nombre):
    m = re.search(r"var " + nombre + r" = (\{.*?\});", html, flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def sustituir_bloque(html, nombre, valor):
    nuevo = "var " + nombre + " = " + json.dumps(
        valor, separators=(",", ":")) + ";"
    html, n = re.subn(r"var " + nombre + r" = \{.*?\};",
                      lambda m: nuevo, html, count=1, flags=re.S)
    return html, n


def elegir_divisa(barras, objetivo):
    """Cierre de la divisa en la fecha objetivo, nunca intradía posterior.

    Devuelve (fecha, valor, provisional). Si la vela de la fecha objetivo
    no existe, se usa la última anterior y va marcada provisional; solo
    si no hay ninguna anterior se acepta una posterior, también marcada.
    """
    anteriores = [b for b in barras if b[0] <= objetivo]
    if anteriores:
        fecha, cierre = anteriores[-1][0], anteriores[-1][4]
        return fecha, cierre, fecha != objetivo
    if barras:
        fecha, cierre = barras[0][0], barras[0][4]
        return fecha, cierre, True
    return None, None, True


def texto_fecha(iso):
    f = datetime.date.fromisoformat(iso)
    return f"{DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]} de {f.year}"


def main():
    limite = fecha_limite()
    with open("index.html", encoding="utf-8") as f:
        html = f.read()
    foto_anterior = bloque_json(html, "DATA") or {}
    fx_anterior = bloque_json(html, "FX") or {}

    # Primera pasada: cada valor con su última vela hasta la fecha límite.
    # Si una descarga falla, se conserva el dato anterior de ese valor y
    # quedará marcado pendiente; la foto no se rompe por un ticker.
    foto = {}
    fallidos = []
    for ticker in TICKERS:
        try:
            foto[ticker] = descargar_recortado(ticker, limite)
        except Exception as e:
            print("Aviso: no pude descargar", ticker, e)
            fallidos.append(ticker)
            if ticker in foto_anterior:
                foto[ticker] = recortar(foto_anterior[ticker], limite)
    if not foto:
        raise SystemExit("Sin datos de ningún valor: se conserva la foto anterior")

    def objetivo_y_pendientes():
        fechas = {t: ultima_fecha(foto[t]) for t in foto}
        objetivo = max(fechas.values())
        pendientes = [t for t in TICKERS
                      if t not in foto or fechas.get(t, "") < objetivo]
        return objetivo, pendientes

    # Reintentos solo para los atrasados respecto a la fecha objetivo:
    # tras el cierre la fuente puede tardar minutos en publicar EE. UU.
    objetivo, pendientes = objetivo_y_pendientes()
    for ronda in range(RONDAS_REINTENTO):
        if not pendientes:
            break
        print(f"Foto incompleta: objetivo {objetivo}, pendientes "
              f"{', '.join(pendientes)}. Reintento {ronda + 1}/"
              f"{RONDAS_REINTENTO} en {ESPERA_S:.0f} s…")
        if ESPERA_S > 0:
            time.sleep(ESPERA_S)
        for ticker in list(pendientes):
            try:
                datos = descargar_recortado(ticker, limite)
            except Exception as e:
                print("Aviso: sigue sin descargar", ticker, e)
                continue
            if ticker not in foto or ultima_fecha(datos) >= ultima_fecha(foto[ticker]):
                foto[ticker] = datos
        objetivo, pendientes = objetivo_y_pendientes()

    comun = min(ultima_fecha(foto[t]) for t in foto)
    completa = not pendientes and len(foto) == len(TICKERS)

    # Nunca retroceder: si la fuente devuelve una foto común más vieja
    # que la ya publicada, se conserva la publicada.
    if foto_anterior:
        comun_anterior = min(
            (ultima_fecha(v) for v in foto_anterior.values() if v.get("bars")),
            default="")
        if comun_anterior and comun < comun_anterior:
            print(f"Aviso: la descarga trae cierre común {comun}, anterior "
                  f"al publicado {comun_anterior}. Se conserva la foto "
                  "publicada y no se toca index.html.")
            return

    for ticker in TICKERS:
        if ticker in foto:
            foto[ticker]["asOf"] = ultima_fecha(foto[ticker])
            foto[ticker]["pending"] = ticker in pendientes
            print(ticker, len(foto[ticker]["bars"]), "sesiones, último cierre",
                  foto[ticker]["asOf"], foto[ticker]["bars"][-1][4],
                  "PENDIENTE" if ticker in pendientes else "")
        else:
            print(ticker, "sin datos ni foto anterior: queda fuera y pendiente")

    # Divisas del cierre de la fecha objetivo, no intradía del día en
    # curso. Si una descarga falla, se conserva el cambio anterior y va
    # marcado provisional con su fecha: nunca se finge que es de hoy.
    divisas = {}
    fechas_divisas = {}
    provisional = False
    for clave, ticker in DIVISAS.items():
        try:
            barras = descargar(ticker)["bars"]
            fecha, cierre, prov = elegir_divisa(barras, objetivo)
            if cierre is None:
                raise ValueError("sin velas de divisa")
            divisas[clave] = round(cierre, 4)
            fechas_divisas[clave] = fecha
            provisional = provisional or prov
            print(ticker, "cierre elegido", fecha, cierre,
                  "PROVISIONAL" if prov else "")
        except Exception as e:
            print("Aviso: no pude descargar", ticker, e,
                  "— se conserva el cambio anterior, provisional")
            if fx_anterior.get(clave) is not None:
                divisas[clave] = fx_anterior[clave]
                fechas_divisas[clave] = fx_anterior.get(clave + "Date") \
                    or fx_anterior.get("date")
            # Provisional salvo que el cambio conservado ya sea, con su
            # fecha acreditada, el del cierre objetivo.
            provisional = provisional or fechas_divisas.get(clave) != objetivo
    fecha_divisas = min([f for f in fechas_divisas.values() if f],
                        default=None)
    bloque_fx = {"date": fecha_divisas, "targetDate": objetivo,
                 "provisional": provisional or fecha_divisas != objetivo}
    bloque_fx.update(divisas)
    for clave, fecha in fechas_divisas.items():
        bloque_fx[clave + "Date"] = fecha

    snapshot = {
        "targetDate": objetivo,
        "commonDate": comun,
        "complete": completa,
        "pending": pendientes,
        "fxDate": fecha_divisas,
        "fxProvisional": bloque_fx["provisional"],
        "generatedAt": datetime.datetime.now(
            ZoneInfo("Europe/Madrid")).isoformat(timespec="minutes"),
    }

    html, n = sustituir_bloque(html, "DATA", foto)
    if n != 1:
        raise SystemExit("No encontré el bloque 'var DATA = ...;' en index.html")
    html, n_fx = sustituir_bloque(html, "FX", bloque_fx)
    if n_fx != 1:
        print("Aviso: no encontré el bloque 'var FX = ...;': "
              "se conserva el cambio anterior")
    html, n_snap = sustituir_bloque(html, "SNAPSHOT", snapshot)
    if n_snap != 1:
        # Página anterior a la 2.4: el bloque se inserta tras el de FX.
        nuevo_snap = "var SNAPSHOT = " + json.dumps(
            snapshot, separators=(",", ":")) + ";"
        html, n_snap = re.subn(r"(var FX = \{.*?\};)",
                               lambda m: m.group(1) + "\n" + nuevo_snap,
                               html, count=1, flags=re.S)
        if n_snap != 1:
            print("Aviso: no pude insertar el bloque SNAPSHOT")

    # Cabecera honesta, anclada a sus spans: completa solo si todos los
    # valores traen la fecha objetivo; si no, fecha común y pendientes.
    # (La página además lo recalcula desde los datos al abrirse.)
    if completa:
        texto = "Foto al cierre del " + texto_fecha(objetivo)
        cuenta = f"{len(TICKERS)} valores · lectura técnica, no recomendación"
    else:
        texto = "Foto incompleta · cierre común del " + texto_fecha(comun)
        cuenta = (f"{len(TICKERS)} valores · {len(pendientes)} pendientes "
                  "de actualizar · lectura técnica, no recomendación")
    html, n_lab = re.subn(r'(<span id="snapshot-label">)[^<]*(</span>)',
                          lambda m: m.group(1) + texto + m.group(2),
                          html, count=1)
    html, n_cnt = re.subn(r'(<span id="snapshot-count">)[^<]*(</span>)',
                          lambda m: m.group(1) + cuenta + m.group(2),
                          html, count=1)
    if n_lab != 1 or n_cnt != 1:
        print("Aviso: no encontré los spans de la cabecera; la página "
              "recalculará la fecha desde los datos al abrirse")

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print("index.html actualizado:", texto)
    if not completa:
        print("::warning::Foto incompleta: objetivo", objetivo,
              "cierre común", comun, "pendientes", ", ".join(pendientes))
    if bloque_fx["provisional"]:
        print("::warning::Divisas provisionales del", fecha_divisas,
              "para una foto con objetivo", objetivo)


if __name__ == "__main__":
    main()
