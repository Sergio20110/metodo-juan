#!/usr/bin/env python3
"""Método Juan: descarga los cierres del día y refresca la foto en index.html.

Lo ejecuta GitHub Actions cada día laborable a las 22:30 (hora peninsular).
También puedes correrlo a mano:  python actualizar.py
Para añadir un valor, mete su ticker en TICKERS y vuelve a ejecutarlo.
También descarga EUR/USD y USD/CAD para el bloque FX: con ellos la página
deriva el precio medio en CAD de Barrick desde el guardado en $ USA.
"""
import datetime
import json
import re
import urllib.request

TICKERS = ["NVDA", "ORCL", "GOOGL", "RKLB", "VST", "SMCI", "MRVL", "INTC",
           "ABX.TO", "SAN.MC", "MSFT", "AVGO", "MA", "AMZN", "PANW"]

DIVISAS = {"eurUsd": "EURUSD=X", "usdCad": "USDCAD=X"}

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def descargar(ticker):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{ticker}?range=7mo&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        datos = json.load(r)
    resultado = datos["chart"]["result"][0]
    meta = resultado["meta"]
    q = resultado["indicators"]["quote"][0]
    barras = []
    for i, ts in enumerate(resultado["timestamp"]):
        fecha = datetime.datetime.fromtimestamp(
            ts, datetime.timezone.utc).strftime("%Y-%m-%d")
        o, h, l, c, v = (q["open"][i], q["high"][i], q["low"][i],
                         q["close"][i], q["volume"][i])
        if None in (o, h, l, c):
            continue
        barras.append([fecha, round(o, 4), round(h, 4), round(l, 4),
                       round(c, 4), v])
    return {
        "name": meta.get("longName") or meta.get("shortName") or ticker,
        "currency": meta.get("currency", "USD"),
        "week52High": meta.get("fiftyTwoWeekHigh"),
        "week52Low": meta.get("fiftyTwoWeekLow"),
        "bars": barras,
    }


def descargar_cambio(ticker):
    barras = descargar(ticker)["bars"]
    return barras[-1][0], barras[-1][4]


def main():
    foto = {}
    ultima_fecha = None
    for ticker in TICKERS:
        foto[ticker] = descargar(ticker)
        ultima = foto[ticker]["bars"][-1][0]
        ultima_fecha = max(ultima_fecha or ultima, ultima)
        print(ticker, len(foto[ticker]["bars"]), "sesiones, último cierre",
              ultima, foto[ticker]["bars"][-1][4])

    # Tipos de cambio para derivar precios medios entre divisas. Si una
    # descarga falla, se conserva el cambio anterior: la foto de cierres
    # no se rompe por una divisa.
    divisas = {}
    fecha_divisas = None
    for clave, ticker in DIVISAS.items():
        try:
            fecha, cierre = descargar_cambio(ticker)
            divisas[clave] = round(cierre, 4)
            fecha_divisas = max(fecha_divisas or fecha, fecha)
            print(ticker, fecha, cierre)
        except Exception as e:
            print("Aviso: no pude descargar", ticker, e)

    with open("index.html", encoding="utf-8") as f:
        html = f.read()

    # Sustituye el bloque de datos incrustado.
    nuevo = "var DATA = " + json.dumps(foto, separators=(",", ":")) + ";"
    html, n = re.subn(r"var DATA = \{.*?\};", lambda m: nuevo, html,
                      count=1, flags=re.S)
    if n != 1:
        raise SystemExit("No encontré el bloque 'var DATA = ...;' en index.html")

    # Sustituye el bloque de tipos de cambio, conservando el par que no
    # se haya podido descargar esta vez.
    if divisas:
        bloque = {}
        m_fx = re.search(r"var FX = (\{.*?\});", html, flags=re.S)
        if m_fx:
            try:
                bloque = json.loads(m_fx.group(1))
            except ValueError:
                bloque = {}
        bloque.update(divisas)
        bloque["date"] = fecha_divisas
        nuevo_fx = "var FX = " + json.dumps(bloque, separators=(",", ":")) + ";"
        html, n_fx = re.subn(r"var FX = \{.*?\};", lambda m: nuevo_fx,
                             html, count=1, flags=re.S)
        if n_fx != 1:
            print("Aviso: no encontré el bloque 'var FX = ...;': "
                  "se conserva el cambio anterior")

    # Actualiza la fecha de la foto en la cabecera.
    f = datetime.date.fromisoformat(ultima_fecha)
    texto = (f"Foto al cierre del {DIAS[f.weekday()]} {f.day} de "
             f"{MESES[f.month - 1]} de {f.year}")
    html = re.sub(r"Foto al cierre del [^<]+", texto, html, count=1)
    html = re.sub(r"\d+ valores · lectura técnica",
                  f"{len(TICKERS)} valores · lectura técnica", html, count=1)

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print("index.html actualizado:", texto)


if __name__ == "__main__":
    main()
