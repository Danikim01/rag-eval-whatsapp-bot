def repartir(cantidad: int, stocks: list[int]) -> list[int]:
    asignado = [0] * len(stocks)
    for _ in range(min(cantidad, sum(max(s, 0) for s in stocks))):
        candidatos = [i for i, s in enumerate(stocks) if asignado[i] < s]
        i = min(candidatos, key=lambda k: (asignado[k], -(stocks[k] - asignado[k])))
        asignado[i] += 1
    return asignado
