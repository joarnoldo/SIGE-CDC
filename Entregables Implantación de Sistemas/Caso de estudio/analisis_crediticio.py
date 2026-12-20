"""Reproduce el análisis del paper. Requiere Python 3 y NumPy.
Uso: python analisis_crediticio.py [ruta_al_CSV_de_UCI]
Sin argumentos, actualiza y abre la vista interactiva. --detalle imprime el informe original.
--generar actualiza la vista sin abrir el navegador. El HTML se puede abrir sin conexión.
"""
import argparse
from contextlib import redirect_stdout
import csv
import hashlib
import io
import json
import webbrowser
from pathlib import Path
from urllib.request import urlopen

import numpy as np

URL = "https://archive.ics.uci.edu/static/public/350/data.csv"
HUELLA = "45bcf4df62ff2e237a74eb155cabfb4bbbc171219a0637daef44fdad07503dd0"
CORTES = (0.20, 0.30, 0.50)


def cargar(ruta):
    if ruta:
        datos = ruta.read_bytes()
    else:
        with urlopen(URL, timeout=60) as respuesta:
            datos = respuesta.read()
    if hashlib.sha256(datos).hexdigest() != HUELLA:
        raise ValueError("El CSV difiere de la versión utilizada en el paper.")
    filas = list(csv.DictReader(io.StringIO(datos.decode("utf-8-sig"))))
    filas.sort(key=lambda f: hashlib.sha256(f["ID"].encode("ascii")).digest())
    if len({f["ID"] for f in filas}) != 30000 or len(filas) != 30000:
        raise ValueError("Se esperaban 30.000 titulares distintos.")
    pagos = np.array([[int(f[f"X{i}"]) for i in range(6, 12)] for f in filas])
    sexo = np.array([int(f["X2"]) for f in filas])
    y = np.array([int(f["Y"]) for f in filas])
    a = (pagos[:, 0] == 1).astype(int)
    b = (pagos[:, 0] >= 2).astype(int)
    c = (pagos[:, 1:] >= 2).sum(axis=1)
    x = np.column_stack((np.ones(len(y)), a, b, c))
    perfil = 6 * (a + 2 * b) + c
    return x, perfil, sexo, y


def logistica(x, y):
    beta = np.zeros(x.shape[1])
    for _ in range(30):
        p = 1 / (1 + np.exp(-x @ beta))
        informacion = x.T @ ((p * (1 - p))[:, None] * x)
        paso = np.linalg.solve(informacion, x.T @ (y - p))
        beta += paso
        if np.max(np.abs(paso)) < 1e-10:
            return beta
    raise ArithmeticError("El ajuste no convergió.")


def auc(y, p):
    # Comparación por pares, con medio acierto para puntajes empatados.
    _, nivel = np.unique(p, return_inverse=True)
    positivos = np.bincount(nivel, weights=y)
    negativos = np.bincount(nivel, weights=1-y)
    menores = np.cumsum(negativos) - negativos
    return positivos @ (menores + negativos / 2) / (positivos.sum() * negativos.sum())


def evaluar(nombre, p, y, sexo):
    resultados = []
    print(f"\n{nombre}: AUC={auc(y, p):.6f}, Brier={np.mean((p-y)**2):.6f}")
    for codigo, grupo in ((1, "H"), (2, "M")):
        seleccion = sexo == codigo
        print(f"{grupo}: riesgo medio={p[seleccion].mean():.4%}, "
              f"incumplimiento observado={y[seleccion].mean():.4%}")
    for corte in CORTES:
        alerta = p >= corte
        tasas, bases, prevalencias = [], [], []
        print(f"\nCorte {corte:.2f} | grupo: alertas, VP, FP, FN, VN")
        for etiqueta, grupo in (("Total", np.ones(len(y), bool)), ("H", sexo == 1),
                                ("M", sexo == 2)):
            positivos = grupo & (y == 1)
            negativos = grupo & (y == 0)
            vp = np.count_nonzero(positivos & alerta)
            fp = np.count_nonzero(negativos & alerta)
            fn = positivos.sum() - vp
            vn = negativos.sum() - fp
            print(f"{etiqueta}: {vp+fp}, {vp}, {fp}, {fn}, {vn}")
            if etiqueta == "Total":
                revisadas, detectadas, falsas = int(vp + fp), int(vp), int(fp)
            if etiqueta != "Total":
                base = np.array([grupo.sum(), negativos.sum(), positivos.sum()])
                tasas.append(np.array([vp+fp, fp, vp]) / base)
                bases.append(base)
                prevalencias.append(positivos.sum() / grupo.sum())
        h, m = tasas
        brecha = h - m
        resultados.append(dict(corte=corte, revisadas=revisadas, detectadas=detectadas,
                               falsas=falsas, grupo_h=h[0], grupo_m=m[0], brecha=100*brecha[0]))
        margen = 1.96 * np.sqrt(h*(1-h)/bases[0] + m*(1-m)/bases[1])
        for titulo, delta, error in zip(("Revisión", "Falsas alarmas", "Sensibilidad"),
                                      brecha, margen):
            print(f"{titulo} H-M: {100*delta:.3f} pp "
                  f"[{100*(delta-error):.3f}, {100*(delta+error):.3f}]")
        r = np.mean(prevalencias)
        _, f, s = (h + m) / 2
        partes = [(prevalencias[0]-prevalencias[1])*(s-f), r*brecha[2], (1-r)*brecha[1]]
        print("Componentes (prevalencia, sensibilidad, falsas alarmas), pp:",
              np.round(100 * np.array(partes), 4))
    return resultados


def analizar(x, perfil, sexo, y):
    prueba, ajuste = slice(0, 9000), slice(9000, None)
    for nombre, tramo in (("Entrenamiento", ajuste), ("Prueba", prueba)):
        for codigo in (1, 2):
            grupo = y[tramo][sexo[tramo] == codigo]
            print(nombre, "H" if codigo == 1 else "M", "cumplen / incumplen:",
                  len(grupo)-grupo.sum(), grupo.sum())
    beta = logistica(x[ajuste], y[ajuste])
    p = 1 / (1 + np.exp(-x[prueba] @ beta))
    n = np.bincount(perfil[ajuste], minlength=18)
    eventos = np.bincount(perfil[ajuste], weights=y[ajuste], minlength=18)
    alterno = ((eventos + 1) / (n + 2))[perfil[prueba]]
    print("Coeficientes (intercepto, A, B, C):", beta)
    print("Brier de referencia:", np.mean((y[prueba] - y[ajuste].mean())**2))
    modelos = {nombre: evaluar(nombre, valores, y[prueba], sexo[prueba])
               for nombre, valores in (("Regresión logística", p), ("Frecuencia por perfil", alterno))}
    print("\nPerfiles de prueba: estado de septiembre, C, cuentas, incumplen, "
          "hombres, mujeres, riesgo logístico, frecuencia suavizada")
    for k in range(18):
        mask = perfil[prueba] == k
        if mask.any():
            print(("no positivo", "1", "2 o más")[k//6], k%6, mask.sum(),
                  y[prueba][mask].sum(), (sexo[prueba][mask] == 1).sum(),
                  (sexo[prueba][mask] == 2).sum(), round(p[mask][0], 5),
                  round(alterno[mask][0], 5))

    return {"modelos": modelos, "cuentas": len(y[prueba]), "impagos": int(y[prueba].sum())}


VISTA = r'''<!doctype html>
<html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Revisión de cuentas de crédito en Taiwán</title>
<style>
:root{font:16px/1.5 "Segoe UI",Arial,sans-serif;color:#173644;background:#f5f5ef}
*{box-sizing:border-box}body{max-width:960px;margin:0 auto;padding:clamp(18px,5vw,60px) 20px}
h1,h2,p{margin:0}h1{font:clamp(30px,5vw,48px)/1.1 Georgia,serif;max-width:760px}
h2{font:26px Georgia,serif}header p{margin:12px 0 22px;color:#46616c}
.controls,article,section{background:white;border:1px solid #cbd5d4;border-radius:10px;padding:18px}
.controls,.cards{display:grid;gap:14px}.controls{grid-template-columns:2fr 1fr}
label{display:block;font-weight:600}select{display:block;width:100%;margin-top:4px;border:1px solid #849b9c;border-radius:5px;padding:8px;color:inherit;background:white;font:inherit}
.cards{grid-template-columns:repeat(3,1fr);margin:14px 0}article span{display:block;color:#45616a}strong{font-size:32px;color:#105d59}
section{margin:14px 0}section p{margin:7px 0}.row{display:grid;grid-template-columns:78px 1fr 74px;gap:10px;align-items:center;margin:10px 0}
.track{background:#e6efec;border-radius:4px;overflow:hidden;height:14px}.fill{background:#16817a;height:100%}.pct{text-align:right}
table{border-collapse:collapse;width:100%;text-align:right}th,td{padding:7px;border-bottom:1px solid #d6e0de}th:first-child,td:first-child{text-align:left}
tr.active{background:#e4f4ef;font-weight:700}.scroll{overflow-x:auto}footer{color:#4a6167;font-size:14px}
@media(max-width:600px){.controls,.cards{grid-template-columns:1fr}.cards{gap:6px}article{display:flex;align-items:center;justify-content:space-between;padding:8px 14px}strong{font-size:24px}}
</style>
<main><header><h1>Revisión de cuentas de crédito en Taiwán</h1><p id="muestra"></p></header>
<div class="controls"><label>Modelo<select id="modelo"></select></label><label>Umbral de revisión<select id="corte"></select></label></div>
<div aria-live="polite"><div class="cards"><article><span>Cuentas en revisión</span><strong id="revisadas"></strong></article>
<article><span>Incumplimientos detectados</span><strong id="detectadas"></strong></article>
<article><span>Falsas alarmas</span><strong id="falsas"></strong></article></div>
<section><h2>Revisión por sexo registrado</h2><p>Porcentaje de cuentas de cada grupo que supera o iguala el umbral.</p>
<div id="grupos"></div><p id="diferencia"></p></section></div>
<section><h2>Comparación de umbrales</h2><div class="scroll"><table><thead><tr><th>Corte</th><th>Revisadas</th><th>Detectadas</th><th>Falsas alarmas</th><th>Brecha H − M (pp)</th></tr></thead><tbody id="filas"></tbody></table></div></section>
<footer>Fuente: UCI, Default of Credit Card Clients. Seguimiento simulado de cuentas existentes, octubre de 2005.</footer></main>
<script type="application/json" id="datos">__DATOS__</script><script>
const datos=JSON.parse(document.getElementById("datos").textContent);
const el=id=>document.getElementById(id);
const entero=n=>n.toLocaleString("de-DE");
const decimal=n=>n.toLocaleString("es",{minimumFractionDigits:2,maximumFractionDigits:2});
const modelos=Object.keys(datos.modelos);
for(const nombre of modelos) el("modelo").add(new Option(nombre,nombre));
datos.modelos[modelos[0]].forEach((fila,i)=>el("corte").add(new Option(decimal(fila.corte),i)));
el("corte").value="1";
el("muestra").textContent=entero(datos.cuentas)+" cuentas de prueba · "+entero(datos.impagos)+" incumplimientos observados";
function mostrar(){
 const filas=datos.modelos[el("modelo").value], i=Number(el("corte").value), actual=filas[i];
 for(const clave of ["revisadas","detectadas","falsas"]) el(clave).textContent=entero(actual[clave]);
 el("grupos").innerHTML=[["Hombres",actual.grupo_h],["Mujeres",actual.grupo_m]].map(([nombre,tasa])=>
 '<div class="row"><span>'+nombre+'</span><div class="track"><div class="fill" style="width:'+100*tasa+'%"></div></div><span class="pct">'+decimal(100*tasa)+' %</span></div>').join("");
 el("diferencia").textContent="Brecha de revisión (hombres menos mujeres): "+decimal(actual.brecha)+" puntos porcentuales.";
 el("filas").innerHTML=filas.map((f,j)=>'<tr class="'+(i===j?"active":"")+'"><td>'+decimal(f.corte)+'</td><td>'+entero(f.revisadas)+'</td><td>'+entero(f.detectadas)+'</td><td>'+entero(f.falsas)+'</td><td>'+decimal(f.brecha)+'</td></tr>').join("");
}
el("modelo").onchange=mostrar;el("corte").onchange=mostrar;mostrar();
</script></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--detalle", action="store_true", help="Mostrar todos los cálculos en consola.")
    modo.add_argument("--generar", action="store_true", help="Actualizar la vista sin abrirla.")
    args = parser.parse_args()
    entradas = cargar(args.csv)
    if args.detalle:
        analizar(*entradas)
        return
    with redirect_stdout(io.StringIO()):
        datos = analizar(*entradas)
    salida = Path(__file__).resolve().with_name("Resultados del paper.html")
    salida.write_text(VISTA.replace("__DATOS__", json.dumps(datos, ensure_ascii=False)),
                      encoding="utf-8")
    print(salida)
    if not args.generar:
        webbrowser.open(salida.as_uri())


if __name__ == "__main__":
    main()
