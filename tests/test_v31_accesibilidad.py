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


@pytest.mark.parametrize("email,url", [(None, "/"), (None, "/ingresar"), (None, "/prueba-de-pasivos"), ("laura@x.com", "/cliente/"),
                                       ("laura@x.com", "/cliente/cartera"), ("laura@x.com", "/trading/BTC"), ("laura@x.com", "/cuenta/"),
                                       ("laura@x.com", "/cliente/cuentas-retiro"), ("admin@x.com", "/admin/estado"), ("op@x.com", "/equipo/soporte")])
def test_un_solo_titulo_principal(nav, email, url):
    """v0.32: el título de cada pantalla es su único h1; el nombre de la marca ya no es un encabezado."""
    html = (nav(email) if email else nav()).get(url).get_data(as_text=True)
    assert html.count("<h1") == 1, url
    assert '<span class="brand-nombre">' in html or url == "/"
