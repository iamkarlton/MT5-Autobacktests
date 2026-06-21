# daily_inside_bar_breakout_1

> Generated on 2026-05-23.

## Idee de trading

TODO: pourquoi cette strategie devrait fonctionner, sur quel marche,
quel timeframe, quel regime.

## EA

- Fichier : `Daily Inside Bar Breakout 1.ex5`
- Doit etre present sous **chaque** `mt5_instances/mt5_NN/MQL5/Experts/`

## Univers

- Symboles : EURUSD
- Timeframes : H1
- Periode : 2021-05-23 -> 2026-05-23

## Workflow recommande

```powershell
# 1. Compiler l'EA et le copier dans chaque instance MT5
# 2. Dry-run pour verifier le nombre de jobs
python scripts/create_batch_jobs.py --strategies daily_inside_bar_breakout_1 --dry-run

# 3. Lancer la campagne
python scripts/create_batch_jobs.py --strategies daily_inside_bar_breakout_1

# 4. Demarrer la plateforme (si pas deja en cours)
start.bat
```
