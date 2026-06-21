# example_strategy

⚠️ **Strategy de référence utilisée par la suite de tests** — ne pas supprimer.

Si vous voulez l'exclure de vos campagnes, n'utilisez pas `--strategies all`
mais listez explicitement vos vraies stratégies, ou créez une copie sous un
autre nom et travaillez avec celle-là.

L'EA `ExampleEA.ex5` n'existe pas dans les instances MT5 par défaut. Si vous
créez accidentellement des jobs pour cette stratégie, ils échoueront avec un
timeout après 1h × 3 retries = 3h. Annulez-les via la dashboard ou en SQL :

```sql
UPDATE jobs SET status='cancelled'
WHERE strategy = 'example_strategy' AND status IN ('pending', 'running');
```
