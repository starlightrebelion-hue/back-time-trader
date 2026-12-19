# QMF -- Quantum Market Field

Motor de trading probabilistico (no un indicador cuantico-fisico literal):
usa econofisica, procesos estocasticos, microestructura y la maquinaria
matematica de los puentes de Schrodinger (difusion + saltos, deriva causal,
fase/lead-lag) para estimar, en cada barra M5:

* `P(TP antes que SL)`, `P(SL antes que TP)`, `P(ninguno, timeout)`,
* la esperanza matematica en unidades R y el tamano (Kelly fraccional),
* la direccion (largo / corto / nada).

**Este repo es solo el motor de senales**, no un motor de validacion. El WFO,
el grid search y el MCPT ya existen en el framework del usuario ("Thinker"/
PYEABridge) -- ver `strategies/01_qmf_field/` para el plug-in y
`strategies/01_qmf_field/qmf_field_decision.py` para el wrapper en vivo.

## Arquitectura

```
qmf/field/        QMF-01/02  volatilidad, ATR, grados de libertad Student-t,
                              saltos (Lee-Mykland), regimenes suaves,
                              mezcla de densidades, barreras dobles
                              (cierre analitico + correccion de colas
                              pesadas calibrada por Monte Carlo).
qmf/liquidity/    QMF-04      flujo de ordenes (BVC / OFI de ticks) y
                  (parcial)   paisaje de liquidez (gradiente, "muros").
qmf/phase/        QMF-03      fase causal (ecHT), desfase, PLV, lead/lag.
qmf/bridge/       QMF-04      puente de Schrodinger discreto (Sinkhorn/IPF),
                  (completo)  solo para diagnostico/uso puntual en vivo.
qmf/drift.py                  deriva condicional (RLS causal + calibracion).
qmf/decision/     QMF-05      EV en R, Kelly, eleccion de direccion.
qmf/data/                     lectores MT5 (barras/ticks/terminal),
                              ticks->barras M5, generador sintetico.
strategies/01_qmf_field/      la estrategia (contrato PYEABridge) y su
                              wrapper en vivo.
tools/local_harness.py        backtest minimo para validar sin el framework.
tests/                        unitarios + invarianza por prefijo (causalidad).
```

## Contrato de estrategia (PYEABridge/Thinker)

```python
build_qmf_field(feed, params, extra_filters=None) -> StrategyDefinition
```

con plug points `entry_signal`, `filters`, `exit_signal`, `sl_updater`,
`trailing` (desactivado: SL/TP fijos en ATR), `params`, `source_refs`. Todas
las reglas leen unicamente `visible[-1]` / `len(visible)`: nunca miran hacia
adelante (ver `tests/test_causality.py`, invarianza por prefijo).

El wrapper en vivo (`qmf_field_decision.py`) expone `DEFAULT_PARAMS`,
`BUILDER`, `RESETEAR_CACHES`, `decide`, `ACEPTA_CLOSED_TRADES`. Si el modulo
real `decision_vivo.make_decide_vivo` del framework esta en el `sys.path`
(o en la variable de entorno `QMF_DECISION_VIVO`) se usa ese; si no, cae a
una implementacion local equivalente.

Si el framework expone `StrategyDefinition`/`EntrySignal` en otra ruta,
ajustar `qmf/strategy_api.py::_CANDIDATES` o la variable de entorno
`QMF_STRATEGY_API`.

## Cache por etapas

El pipeline (`field -> liquidity -> phase -> drift -> decision`) se cachea de
forma jerarquica: la clave de cada etapa combina un fingerprint de los datos,
la clave de la(s) etapa(s) de la que depende y solo los parametros que le
corresponden (`STAGE_PARAMS` en `qmf_field.py`). Cambiar un parametro de
decision (p.ej. `min_ev_r`) no recalcula `field`/`liquidity`/`phase`/`drift`
-- importante para la velocidad del grid search del WFO.

## Estado conocido de la calibracion

En el diagnostico original (sobre datos sinteticos) el modelo sobreestimaba
sistematicamente `P(TP)` frente a lo observado. Causa dominante identificada:
**subdeteccion de saltos** por Lee-Mykland a `alpha=0.01` (la intensidad
estimada queda muy por debajo de la real en el regimen de estres). La
correccion de colas pesadas por Monte Carlo (`qmf/field/barrier_calibration.py`)
es correcta pero **pequena** en el punto de operacion tipico de esta
estrategia (grados de libertad ~5-6, distancia a la barrera ~0.4-0.5 sigmas a
horizonte): no explica el grueso del desajuste.

Queda **sin resolver** un sesgo residual en el reparto TP:SL incluso
corrigiendo por intensidad de saltos real y por colas pesadas. El generador
sintetico (`qmf/data/synthetic.py`) construye las mechas con una asimetria
ligada al retorno de la propia barra (simula "cacerias de stop"), lo que es
un confundidor plausible de esta medicion. **Recomendacion**: repetir el
diagnostico de calibracion contra datos reales de MT5 (tick o M5) antes de
confiar en los numeros de probabilidad para operar en vivo.

## Datos

* `qmf.data.mt5_loader`: lee exportaciones nativas de MT5 (barras y ticks) o
  descarga directamente del terminal (paquete `MetaTrader5`, solo Windows).
  **No hace falta en PYEABridge**: ese framework ya trae su propio lector de
  barras; este modulo es para correr/backtestear el motor QMF de forma
  independiente (tests, notebooks, validacion fuera del bridge).
* `qmf.data.ticks_to_bars`: agrega ticks a barras M5 con un proxy de OFI de
  nivel 1 (CFD, sin libro de ordenes real).
* `qmf.data.synthetic`: generador con regimenes, saltos y un flujo latente
  que precede al precio (para tests y para el arnes local).

## Correr los tests

```bash
pip install -e ".[dev]"
python -m pytest tests -q
```

## Uso independiente (fuera de PYEABridge)

```python
from qmf.data.synthetic import synthetic_bars, feed_from_dataframe
from qmf.strategy_loader import load_qmf_field
from tools.local_harness import run_backtest, summarize

qmf_field = load_qmf_field()
feed = feed_from_dataframe(synthetic_bars(n=5000, seed=1))
strat = qmf_field.build_qmf_field(feed, {})
trades = run_backtest(feed, strat, cost_r=0.05)
print(summarize(trades))
```
