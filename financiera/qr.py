"""Generador de códigos QR propio (sin dependencias): modo byte, corrección de errores nivel M, versiones 1 a 10.

Sigue la norma ISO/IEC 18004: patrones de posición, sincronismo y alineación, información de formato y de versión,
Reed-Solomon sobre GF(256) con el polinomio 0x11D, intercalado de bloques y elección de la máscara con menor penalización.
Alcanza para enlaces de cobro de hasta 213 bytes. Devuelve la matriz o un SVG listo para insertar en la página."""

# Nivel M: códigos de corrección por bloque y cantidad de bloques, por versión (índice 0 sin uso)
_ECC_M = (None, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26)
_BLOQUES_M = (None, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5)
_FORMATO_M = 0  # bits de nivel para M


class ErrorQR(ValueError):
    pass


def _mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _divisor(grado):
    r = [0] * (grado - 1) + [1]
    raiz = 1
    for _ in range(grado):
        for j in range(grado):
            r[j] = _mul(r[j], raiz)
            if j + 1 < grado:
                r[j] ^= r[j + 1]
        raiz = _mul(raiz, 0x02)
    return r


def _resto(datos, divisor):
    r = [0] * len(divisor)
    for b in datos:
        f = b ^ r.pop(0)
        r.append(0)
        for i, c in enumerate(divisor):
            r[i] ^= _mul(c, f)
    return r


def _modulos_datos(v):
    n = (16 * v + 128) * v + 64
    if v >= 2:
        a = v // 7 + 2
        n -= (25 * a - 10) * a - 55
        if v >= 7:
            n -= 36
    return n


def _capacidad(v):
    return _modulos_datos(v) // 8 - _ECC_M[v] * _BLOQUES_M[v]


def _alineacion(v, lado):
    if v == 1:
        return []
    n = v // 7 + 2
    paso = (v * 4 + n * 2 + 1) // (n * 2 - 2) * 2
    return [6] + sorted(lado - 7 - i * paso for i in range(n - 1))


def _bits_formato(mascara):
    d = _FORMATO_M << 3 | mascara
    r = d
    for _ in range(10):
        r = (r << 1) ^ ((r >> 9) * 0x537)
    return (d << 10 | r) ^ 0x5412


def _bits_version(v):
    r = v
    for _ in range(12):
        r = (r << 1) ^ ((r >> 11) * 0x1F25)
    return v << 12 | r


class _Matriz:
    def __init__(self, v):
        self.v, self.n = v, v * 4 + 17
        self.m = [[False] * self.n for _ in range(self.n)]
        self.fija = [[False] * self.n for _ in range(self.n)]

    def poner(self, x, y, oscuro):
        self.m[y][x] = oscuro
        self.fija[y][x] = True

    def patrones(self):
        n = self.n
        for i in range(n):
            self.poner(6, i, i % 2 == 0)
            self.poner(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self.poner(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _alineacion(self.v, n)
        for i, a in enumerate(pos):
            for j, b in enumerate(pos):
                if (i, j) in ((0, 0), (0, len(pos) - 1), (len(pos) - 1, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.poner(a + dx, b + dy, max(abs(dx), abs(dy)) != 1)
        self.formato(0)
        if self.v >= 7:
            bits = _bits_version(self.v)
            for i in range(18):
                b = (bits >> i) & 1 == 1
                a, c = n - 11 + i % 3, i // 3
                self.poner(a, c, b)
                self.poner(c, a, b)

    def formato(self, mascara):
        n, bits = self.n, _bits_formato(mascara)
        b = lambda i: (bits >> i) & 1 == 1  # noqa: E731
        for i in range(6):
            self.poner(8, i, b(i))
        self.poner(8, 7, b(6))
        self.poner(8, 8, b(7))
        self.poner(7, 8, b(8))
        for i in range(9, 15):
            self.poner(14 - i, 8, b(i))
        for i in range(8):
            self.poner(n - 1 - i, 8, b(i))
        for i in range(8, 15):
            self.poner(8, n - 15 + i, b(i))
        self.poner(8, n - 8, True)

    def datos(self, palabras):
        n, i, total = self.n, 0, len(palabras) * 8
        derecha = n - 1
        while derecha >= 1:
            if derecha == 6:
                derecha = 5
            for vert in range(n):
                for j in range(2):
                    x = derecha - j
                    y = n - 1 - vert if ((derecha + 1) & 2) == 0 else vert
                    if not self.fija[y][x] and i < total:
                        self.m[y][x] = (palabras[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            derecha -= 2

    def enmascarar(self, k):
        f = (lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0, lambda x, y: (x + y) % 3 == 0,
             lambda x, y: (x // 3 + y // 2) % 2 == 0, lambda x, y: x * y % 2 + x * y % 3 == 0,
             lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0, lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0)[k]
        for y in range(self.n):
            for x in range(self.n):
                if not self.fija[y][x] and f(x, y):
                    self.m[y][x] = not self.m[y][x]

    def penalizacion(self):
        n, m, p = self.n, self.m, 0
        for filas in (m, [list(c) for c in zip(*m)]):
            for fila in filas:
                corrida, previo = 0, None
                for c in fila:
                    if c == previo:
                        corrida += 1
                    else:
                        if corrida >= 5:
                            p += corrida - 2
                        corrida, previo = 1, c
                if corrida >= 5:
                    p += corrida - 2
                s = "".join("1" if c else "0" for c in fila)
                p += 40 * (s.count("10111010000") + s.count("00001011101"))
        for y in range(n - 1):
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    p += 3
        oscuros = sum(sum(f) for f in m)
        p += abs(oscuros * 20 - n * n * 10) // (n * n) * 10
        return p


def matriz(texto):
    """Matriz de módulos (True = oscuro) para `texto` (str o bytes)."""
    datos = texto.encode("utf-8") if isinstance(texto, str) else bytes(texto)
    v = next((v for v in range(1, 11) if 4 + (8 if v < 10 else 16) + 8 * len(datos) <= _capacidad(v) * 8), None)
    if v is None:
        raise ErrorQR("El texto es demasiado largo para un código QR de esta plataforma (máximo 213 bytes).")
    bits = [0, 1, 0, 0]
    cuenta = 8 if v < 10 else 16
    bits += [(len(datos) >> i) & 1 for i in reversed(range(cuenta))]
    for b in datos:
        bits += [(b >> i) & 1 for i in reversed(range(8))]
    cap = _capacidad(v) * 8
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    palabras = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    relleno = 0xEC
    while len(palabras) < _capacidad(v):
        palabras.append(relleno)
        relleno ^= 0xEC ^ 0x11
    # bloques + corrección de errores, intercalados
    nb, ecc = _BLOQUES_M[v], _ECC_M[v]
    crudo = _modulos_datos(v) // 8
    cortos, largo_corto = nb - crudo % nb, crudo // nb
    div = _divisor(ecc)
    bloques, k = [], 0
    for i in range(nb):
        largo = largo_corto - ecc + (0 if i < cortos else 1)
        d = palabras[k:k + largo]
        k += largo
        bloques.append((d, _resto(d, div)))
    final = []
    for i in range(max(len(d) for d, _ in bloques)):
        final += [d[i] for d, _ in bloques if i < len(d)]
    for i in range(ecc):
        final += [e[i] for _, e in bloques]
    # elegir la máscara con menor penalización
    mejor = None
    for k in range(8):
        mt = _Matriz(v)
        mt.patrones()
        mt.datos(final)
        mt.enmascarar(k)
        mt.formato(k)
        p = mt.penalizacion()
        if mejor is None or p < mejor[0]:
            mejor = (p, mt)
    return mejor[1].m


def svg(texto, etiqueta="Código QR", margen=4):
    """SVG con un único trazado: nítido a cualquier tamaño, sin imágenes externas (compatible con la CSP)."""
    m = matriz(texto)
    n = len(m) + margen * 2
    d = "".join(f"M{x + margen},{y + margen}h1v1h-1z" for y, fila in enumerate(m) for x, c in enumerate(fila) if c)
    from markupsafe import escape
    return (f'<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" role="img" aria-label="{escape(etiqueta)}" '
            f'shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/><path d="{d}" fill="#000"/></svg>')
