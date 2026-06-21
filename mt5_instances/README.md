# MT5 instances

Copy your portable MT5 install from the sibling project:

```
xcopy "..\MT5 BACKTESTS 3\mt5_instances\mt5_01" "mt5_instances\mt5_01\" /E /I
```

Then verify `config/mt5_instances.yaml` points to `mt5_instances/mt5_01`.

Each instance needs compiled `.ex5` files under `MQL5/Experts/`.
