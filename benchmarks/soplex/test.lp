\ Small LP instance for benchmarking — diet problem variant
\ Minimize cost of a diet that meets nutritional requirements
minimize
  cost: 2 bread + 3.5 milk + 8 cheese + 1.5 potato + 4.2 fish + 2.3 maize
subject to
  protein: 3.7 bread + 8 milk + 7.4 cheese + 2.2 potato + 8 fish + 3 maize >= 55
  fat: 2.4 bread + 5 milk + 6.6 cheese + 0.4 potato + 7.5 fish + 1 maize >= 33
  carbs: 12 bread + 11.7 milk + 3.5 cheese + 22.7 potato + 0 fish + 70 maize >= 70
  calories: 250 bread + 300 milk + 370 cheese + 180 potato + 400 fish + 150 maize >= 2000
  fiber: 4 bread + 0 milk + 0 cheese + 3.5 potato + 0 fish + 8 maize >= 25
bounds
  0 <= bread <= 10
  0 <= milk <= 10
  0 <= cheese <= 10
  0 <= potato <= 10
  0 <= fish <= 10
  0 <= maize <= 10
end
