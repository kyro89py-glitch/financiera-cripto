"""v0.31 · Accesibilidad: enlace para saltar al contenido y región principal en todas las pantallas."""
import pytest


@pytest.mark.parametrize("url", ["/", "/ingresar", "/abrir-cuenta", "/recuperar", "/condiciones", "/prueba-de-pasivos"])
def test_publicas_tienen_salto_y_region_principal(nav, url):
    html = nav().get(url).get_data(as_text=True)
    assert '<a class="saltar" href="#contenido">Saltar al contenido</a>' in html
    assert html.count('id="contenido"') == 1 and '<main id="contenido"' in html


def test_internas_tienen_salto_y_region_principal(nav):
    for email, url in (("laura@x.com", "/cliente/"), ("laura@x.com", "/cliente/perfil"), ("cum@x.com", "/equipo/antilavado")):
        html = nav(email).get(url).get_data(as_text=True)
        assert html.count('id="contenido"') == 1 and '<main id="contenido" tabindex="-1">' in html
