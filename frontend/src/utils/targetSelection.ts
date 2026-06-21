import type { BatchTarget, LastTargetSelection } from "../api";

export function targetKey(symbol: string, timeframe: string) {
  return `${symbol.toUpperCase()}|${timeframe.toUpperCase()}`;
}

export type TargetSelectionState = {
  selectedSymbols: Set<string>;
  selectedTimeframes: Set<string>;
  excludedKeys: Set<string>;
  customTargets: BatchTarget[];
};

export function selectionToStored(state: TargetSelectionState): LastTargetSelection {
  return {
    selected_symbols: [...state.selectedSymbols],
    selected_timeframes: [...state.selectedTimeframes],
    excluded_keys: [...state.excludedKeys],
    custom_targets: [...state.customTargets],
  };
}

export function selectionFromStored(stored: LastTargetSelection): TargetSelectionState {
  return {
    selectedSymbols: new Set(stored.selected_symbols),
    selectedTimeframes: new Set(stored.selected_timeframes),
    excludedKeys: new Set(stored.excluded_keys),
    customTargets: [...stored.custom_targets],
  };
}

export function selectionFromTargets(
  targets: BatchTarget[],
  universeSymbols: string[],
  universeTimeframes: string[],
): TargetSelectionState {
  const universeSymSet = new Set(universeSymbols);
  const universeTfSet = new Set(universeTimeframes);
  const targetKeys = new Set(targets.map((t) => targetKey(t.symbol, t.timeframe)));
  const selectedSymbols = new Set<string>();
  const selectedTimeframes = new Set<string>();
  const customTargets: BatchTarget[] = [];

  for (const t of targets) {
    const inUniverse = universeSymSet.has(t.symbol) && universeTfSet.has(t.timeframe);
    if (inUniverse) {
      selectedSymbols.add(t.symbol);
      selectedTimeframes.add(t.timeframe);
    } else {
      customTargets.push(t);
    }
  }

  const excludedKeys = new Set<string>();
  for (const sym of selectedSymbols) {
    for (const tf of selectedTimeframes) {
      const key = targetKey(sym, tf);
      if (!targetKeys.has(key)) excludedKeys.add(key);
    }
  }

  return { selectedSymbols, selectedTimeframes, excludedKeys, customTargets };
}

export function defaultSelection(
  universeSymbols: string[],
  universeTimeframes: string[],
): TargetSelectionState {
  const sym = universeSymbols[0] ?? "EURUSD";
  const tf = universeTimeframes[0] ?? "H1";
  return {
    selectedSymbols: new Set([sym]),
    selectedTimeframes: new Set([tf]),
    excludedKeys: new Set(),
    customTargets: [],
  };
}
