"""QMF - Quantum Market Field: motor de trading probabilistico.

No aplica mecanica cuantica a los precios. Usa las herramientas matematicas
que comparten la fisica estadistica, los procesos estocasticos y la
microestructura (densidades condicionales, operadores de evolucion, campos de
costo, fases causales y puentes de Schrodinger) para reconstruir el *estado
probabilistico* del mercado barra a barra y decidir si una operacion tiene
esperanza matematica positiva.

Modulos (ver docs/QMF_DESIGN.md):

    QMF-01  qmf.field       volatilidad, saltos, regimenes, densidad, barreras TP/SL
    QMF-02  qmf.liquidity   presion de flujo (BVC/OFI) y paisaje de liquidez U(x)
    QMF-03  qmf.phase       fase causal (ecHT), desfase flujo-precio y precedencia
    QMF-04  qmf.bridge      puente de Schrodinger discreto con saltos
    QMF-05  qmf.decision    P(TP), P(SL), P(timeout), EV y tamano
            qmf.drift       deriva causal (RLS con retardo de horizonte)

La estrategia enchufable al framework PYEABridge vive en
``strategies/01_qmf_field/qmf_field.py``. Todo lo que se precalcula es
estrictamente causal: el valor en la barra ``i`` solo depende de barras
``<= i`` (ver ``tests/test_causality.py``).
"""

__version__ = "0.1.0"
