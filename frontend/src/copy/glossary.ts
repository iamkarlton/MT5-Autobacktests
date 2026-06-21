export const GLOSSARY: Record<string, string> = {
  ohlc: "Tri rapide sur barres 1 minute — permet de tester beaucoup de combinaisons de paramètres.",
  tick: "Simulation fine (chaque transaction) pour vérifier qu’un candidat tient en conditions réalistes.",
  wfa: "Validation temporelle : la stratégie est testée sur des périodes « futures » qu’elle n’a pas vues à l’optimisation.",
  oos: "Hors échantillon : période simulée comme dans le futur, non utilisée pour choisir les paramètres.",
  pf: "Profit factor : gains totaux ÷ pertes totales. Au-dessus de 1, la stratégie est globalement gagnante.",
  drawdown: "Baisse maximale du capital depuis un pic.",
  robust: "Candidat retenu pour le verdict — doit valider tous les critères WFA.",
  research: "Meilleur score exploratoire — utile pour comparer, parfois moins stable.",
  wfa_score: "Score composite de robustesse sur les fenêtres de validation temporelle (0 à 1).",
};
