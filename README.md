# Financiera Cripto

Plataforma de inversión en criptomonedas para operar con clientes reales, con dos espacios:

- **Portal del cliente:** su cartera (también en 3D), aportes y retiros, movimientos, estados de cuenta mensuales para imprimir, su legajo de documentos y avisos.
- **Compra y venta tipo exchange:** además de las carteras armadas por la casa, el cliente puede depositar en su saldo y comprar o vender cada moneda por su cuenta, con mercado en vivo, página por moneda, favoritas y billetera.
- **Herramientas de exchange:** órdenes por precio (límite y stop), conversión directa entre monedas, gráfico de velas y portada pública.
- **Red de clientes:** apertura de cuenta en línea, envíos instantáneos entre clientes por correo o cédula, resultado por moneda y app instalable en el celular.
- **Trading en tiempo real:** 27 criptomonedas con precios que se actualizan cada pocos segundos, pantalla de trading con velas de 1 minuto a 1 semana, libro de órdenes, operaciones del mercado y órdenes de mercado, límite y stop con revisión antes de confirmar; mercados con volumen, capitalización, buscador, categorías y mapa de calor.
- **Cuenta completa:** saldo disponible y bloqueado, movimientos con buscador y detalle, depósitos y retiros con método, comisiones y revisión, dispositivos y sesiones, avisos de seguridad y privacidad.
- **Terminal profesional (v0.20):** órdenes OCO, toma de ganancia y corte de pérdida al comprar, gráfico con zoom y desplazamiento, indicadores configurables y análisis de cada moneda.
- **Inicio inteligente (v0.20):** panel personalizable, rendimiento por período frente a Bitcoin y al Top 10, riesgo, alertas y observaciones informativas, centro de avisos por categoría.
- **Más herramientas (v0.20):** comparación de monedas, alertas por variación, comprobantes verificables, historial exportable, vista en guaraníes, centro de seguridad, niveles y límites, ayuda con consultas, Academia, Earn informativo y análisis de cartera.
- **Seguridad reforzada (v0.20):** límites de tasa, cifrado de datos sensibles, respaldos cifrados con prueba de restauración, monitoreo antilavado con listas de sanciones, recuperación de contraseña, idempotencia, `/salud` y `/metricas`.
- **Identidad y personalización (v0.30):** «Mi cuenta» con foto recortable, nombre de usuario único, identificador de cuenta, perfil público opcional sin datos financieros, correo con verificación, correcciones de datos verificados y cierre de cuenta con revisión, preferencias guardadas en la cuenta y centro de actividad.
- **Más control para el cliente (v0.30):** notificaciones por tipo y canal, inicio con favoritos, accesos rápidos y vistas guardadas, gráfico de trading con dibujos, comparación, plantillas y anotaciones, estadísticas de operaciones (marcadas como simuladas cuando lo son), centro de transferencias con revisión previa, noticias y acontecimientos con fuente verificable y herramientas con simulador histórico.
- **Administración con control dual (v0.30):** las acciones críticas las aprueba otra persona, incidencias con seguimiento, perfil completo del cliente con datos sensibles enmascarados y consulta registrada, y reporte de indicadores.
- **Cobros, seguridad y transparencia (v0.31):** cobros con QR y pedidos de dinero, agenda de contactos, notificaciones push cifradas, ingreso con passkeys, stop dinámico y vencimiento de órdenes, alertas por indicadores, límites personales, certificado anual verificable, soporte en vivo, reglas antilavado y permisos editables con control dual, expediente para el ROS, prueba de pasivos verificable por cada cliente y fuentes de noticias con importación programada.
- **Operación más segura y medible (v0.32):** cuentas de retiro registradas a nombre del titular (cifradas, con 24 horas de espera), tiempos de respuesta del soporte, estado del sistema con avisos a Administración, prueba de carga con sus correcciones y un título principal por pantalla.
- **Hecho para Paraguay:** depósitos y retiros en guaraníes con el tipo de cambio de la casa, compras automáticas para ahorrar de a poco, alertas de precio y un resumen anual de criptoactivos por cliente.
- **Panel del equipo:** aprobación de operaciones con controles de cumplimiento y doble firma, fichas de clientes con legajo, revisión de documentos, conciliación de custodia, comisiones de gestión, bitácora inalterable, precios y usuarios.
- **Ejecución en Binance:** al aprobar, las compras y ventas se envían como órdenes de mercado a Binance (o a su red de pruebas) y el libro se asienta con las cantidades, precios y comisiones reales. Sin Binance configurado, un simulador ejecuta al precio vigente.

Es un sistema propio e independiente: corre en tu servidor y guarda todo en tu base de datos. Los únicos servicios externos son opcionales: Binance para ejecutar y cotizar, CoinGecko para los precios cuando no se usa Binance (también se cargan a mano) y un servidor de correo para los avisos por email.

> **Estado:** versión 0.32, lista para pruebas internas con el equipo y para operar en la red de pruebas de Binance. **No está lista para operar con dinero real.** Las transferencias a otras entidades están en modo demostración, la prueba de pasivos todavía no se compara con activos en custodia reales y el envío de push, la importación de noticias y los correos necesitan salida a internet desde el servidor. Antes de recibir dinero de clientes lee [Antes de operar con dinero real](#antes-de-operar-con-dinero-real).

---

## Probarlo sin instalar nada

Con una cuenta de GitHub, abre [este enlace](https://codespaces.new/kyro89py-glitch/financiera-cripto?quickstart=1) y toca **Create codespace**. En unos minutos se instala, carga la demostración y se abre en el navegador. Las cuentas y la contraseña están más abajo. Los Codespaces son gratis hasta 60 horas por mes en una cuenta personal.

## Probarlo en tu computadora

**La forma fácil:** instala Python desde https://www.python.org/downloads/ (en Windows, marca *Add python.exe to PATH*), descarga este proyecto (botón verde **Code → Download ZIP**), descomprímelo y haz doble clic en `INICIAR-WINDOWS.bat` o en `INICIAR-MAC.command`. La primera vez instala lo necesario y carga la demostración; después se abre sola en el navegador. En Mac, si aparece un aviso de seguridad, haz clic derecho sobre el archivo → **Abrir**.

**A mano**, con Python 3.11 o superior:

```bash
python -m venv .venv
source .venv/bin/activate            # en Windows: .venv\Scripts\activate
pip install -r requirements.txt

export FINANCIERA_ENTORNO=desarrollo  # en Windows: set FINANCIERA_ENTORNO=desarrollo
flask --app financiera sembrar-demo   # carga datos de demostración
flask --app financiera run
```

Abre http://127.0.0.1:5000. Todas las cuentas de demostración usan la contraseña `Demo-2026!`.

| Cuenta | Rol | Para ver |
|---|---|---|
| `lucia@demo.local` | Cliente | Portal con cartera, estados de cuenta, legajo completo y un retiro rechazado |
| `patricia@demo.local` | Cliente | Aporte pendiente en una cartera con más riesgo que su perfil |
| `hugo@demo.local` | Cliente | Identidad sin verificar; todavía tiene que aceptar las condiciones |
| `operaciones@demo.local` | Operaciones | Cola de aprobaciones y alta de clientes |
| `cumplimiento@demo.local` | Cumplimiento | Segunda firma, documentos por revisar, conciliación, bitácora y reportes |
| `admin@demo.local` | Administración | Todo lo anterior, precios, comisiones y usuarios del equipo |

---

## Qué hace

### Roles

| Rol | Puede |
|---|---|
| Cliente | Ver su cartera, pedir aportes y retiros, cancelar solicitudes pendientes, subir sus documentos, ver e imprimir sus estados de cuenta |
| Operaciones | Aprobar o rechazar operaciones (primera firma), dar de alta clientes, subir documentos al legajo, generar contraseñas temporales |
| Cumplimiento | Lo anterior más la segunda firma, revisar documentos, verificar identidades, registrar el origen de los fondos, conciliar la custodia, ver la bitácora y exportar reportes |
| Administración | Todo lo anterior, cargar precios, cobrar comisiones y gestionar los usuarios del equipo |

### Cómo fluye el dinero

1. El cliente elige una cartera modelo (Reserva, Equilibrio o Impulso), transfiere y pide el aporte con el número de comprobante.
2. El equipo confirma la recepción y aprueba. El sistema compra cada activo según los pesos del modelo **al precio de ese momento**.
3. Para retirar, el sistema usa primero el saldo en dólares y vende el resto en proporción a cada tenencia.
4. Cada mes cerrado se cobra la comisión de gestión (por defecto 1,5 % anual, la doceava parte por mes) sobre el valor de la cartera al cierre del mes; el primer mes se cobra en proporción a los días invertidos. Es idempotente: un cliente nunca paga dos veces el mismo mes.
5. El cliente recibe un aviso en el portal (y por correo, si está configurado) cuando se aprueba o rechaza algo, y tiene un estado de cuenta por mes con valor inicial, aportes, retiros, comisiones, resultado de mercado y valor final.

### Alta y debida diligencia

1. Operaciones da de alta al cliente con su perfil de riesgo (conservador, moderado o arriesgado) y le entrega una contraseña temporal.
2. En su primer ingreso el cliente cambia la contraseña y **acepta las condiciones del servicio y el aviso de riesgos**; queda registrado con la versión y la fecha.
3. El cliente (o el equipo) sube los documentos obligatorios: identidad y domicilio para personas; estatutos y representante para empresas. Solo se aceptan PDF, JPG o PNG verificados por su contenido, no por la extensión.
4. Cumplimiento revisa cada documento. La identidad solo se puede marcar como verificada cuando todos los obligatorios están aceptados.

### Controles automáticos

Al aprobar, el sistema verifica:

- **Identidad verificada:** nada se aprueba si Cumplimiento no la verificó.
- **Origen de los fondos:** los aportes desde US$ 10.000 lo necesitan registrado.
- **Doble firma:** las operaciones desde US$ 25.000 necesitan dos personas distintas, y la segunda tiene que ser de Cumplimiento o de Administración.
- **Precios vigentes:** no se ejecuta con precios de más de 60 minutos.
- **Saldo suficiente:** un retiro no puede superar el valor de la cartera menos los retiros ya pedidos.
- **Idoneidad:** si el cliente elige una cartera con más riesgo que su perfil, tiene que confirmarlo de forma expresa, y la operación queda marcada para el equipo.

### Conciliación de custodia

Cumplimiento registra los saldos reales del banco y de cada criptomoneda en custodia; el sistema los compara con el libro contable y guarda el resultado sin posibilidad de modificarlo. Si hay diferencias, o si pasa más de un día sin conciliar, aparece una alerta en el panel. Con Binance conectado, el botón **Traer saldos de Binance** completa el formulario con los saldos de la cuenta; el saldo bancario en dólares se sigue cargando a mano.

### Ejecución de órdenes

Cada operación aprobada se divide en **tramos**, uno por activo, y pasa por estos pasos:

1. **Plan:** con los precios vigentes y las reglas del par en Binance (importe mínimo por orden, incremento de cantidad). En un aporte, si un tramo no llega al mínimo del exchange, ese dinero queda en dólares. En un retiro, los tramos chicos se juntan en la venta de la tenencia más grande. Antes de aprobar un aporte se verifica que haya USDT libre suficiente en la cuenta.
2. **Envío:** cada tramo tiene un id de orden propio y fijo (`fc-<operación>-<C|V>-<activo>`). Antes de enviarlo se marca como *enviado*; si la respuesta se pierde, al reintentar primero se consulta a Binance. **Nunca se compra ni se vende dos veces lo mismo.**
3. **Liquidación:** cuando todos los tramos terminaron, se asientan en el libro las cantidades netas de comisión, el precio promedio y el número de orden de Binance. Una comisión cobrada en BNB la absorbe la casa.

Si Binance rechaza un tramo (saldo insuficiente, filtro del par, mantenimiento), la operación queda **En ejecución** con una alerta alta, y se reintenta desde su pantalla sin repetir lo ya ejecutado. Desde **Ajustes → Ejecución**, Administración y Cumplimiento pueden activar una **pausa de emergencia** que detiene todo envío; solo Administración la levanta.

El USDT es la moneda contra la que se opera en Binance: el tramo de USDT de una cartera es una conversión interna 1:1, sin orden. El dinero que llega al banco en dólares se convierte a USDT y se deposita en Binance antes de aprobar los aportes; al pagar retiros, el USDT de las ventas se convierte y se transfiere desde el banco. Esa tesorería es manual.

Los umbrales se cambian en la configuración.

---

## Cómo está construido

- **Python + Flask + SQLite.** Sin dependencias de interfaz: las pantallas y los gráficos (SVG) se generan en el servidor y el JavaScript solo agrega la vista 3D, la vista previa del aporte y pequeñas ayudas.
- **Migraciones numeradas** en `financiera/migraciones/`: al arrancar se aplican las que falten, cada una en su transacción.
- **Montos exactos:** los dólares se guardan en centavos y las criptomonedas en unidades de 0,00000001, siempre como enteros. Nunca se usan decimales de coma flotante.
- **Libro contable de solo inserción:** cada depósito, compra, venta y pago es un asiento. Los saldos se calculan sumando asientos. La base de datos impide modificar o borrar asientos y órdenes.
- **Bitácora inalterable:** cada acción queda registrada con autor, hora e IP. Cada registro guarda la huella SHA-256 del anterior, así que cualquier alteración directa en la base se detecta. La pantalla de Cumplimiento la verifica en cada visita, y también se puede verificar con `flask --app financiera verificar-bitacora`.

```
financiera/
  __init__.py        configuración, cabeceras de seguridad y arranque
  migraciones/       esquema de la base en pasos numerados (tablas, disparadores, datos base)
  seguridad.py       contraseñas (scrypt), sesiones, CSRF, dos pasos, permisos, condiciones
  auditoria.py       bitácora encadenada
  operaciones.py     reglas de aportes y retiros, idoneidad, doble firma, alertas
  ejecucion.py       motor de ejecución en dos fases: plan, envío idempotente, liquidación, pausa
  exchange.py        conexión con Binance (API REST firmada) y simulador con la misma interfaz
  cartera.py         tenencias, valuación, estados de cuenta mensuales
  comisiones.py      comisión de gestión mensual
  conciliacion.py    conciliación del libro con los saldos reales
  documentos.py      legajo: validación de archivos, revisión, faltantes
  notificaciones.py  avisos en el portal y cola de correos
  graficos.py        geometría de los gráficos SVG
  precios.py         precios manuales, desde Binance o desde CoinGecko, historial y antigüedad
  cuentas.py         alta de usuarios y clientes, verificaciones
  demo.py            datos de demostración
  rutas_*.py         pantallas de acceso, cliente, equipo, administración y documentos
  templates/         pantallas
  static/            estilos y JavaScript (sin recursos externos)
tests/               120 pruebas automáticas (incluye una imitación completa de la API de Binance)
```

### Seguridad incluida

- Contraseñas con scrypt y sal individual, mínimo 10 caracteres con letras y números.
- Verificación en dos pasos (TOTP, compatible con Google Authenticator y similares). Es obligatoria para el equipo en producción y opcional para clientes. Los códigos no se pueden reutilizar.
- Bloqueo de la cuenta por 15 minutos tras 5 intentos fallidos. El mensaje de error es el mismo exista o no el correo.
- Cierre de sesión por 30 minutos de inactividad. Cambiar la contraseña o restablecer un acceso cierra las demás sesiones.
- Protección CSRF en todos los formularios.
- Cookies `HttpOnly`, `SameSite=Lax` y `Secure` en producción.
- Política de seguridad de contenido estricta: solo scripts propios y ninguna carga externa. También HSTS, `X-Frame-Options` y `nosniff`.
- Contraseñas temporales que se muestran una sola vez y obligan a elegir una propia.

---

## Poner en producción

### Opción recomendada: Docker con HTTPS automático

En un servidor con Docker y un dominio que apunte a él:

```bash
cp .env.example .env        # completa DOMINIO, SECRET_KEY y los datos bancarios
docker compose up -d --build
docker compose exec app flask --app financiera crear-admin
```

Esto levanta tres servicios:

- **La aplicación**, con 3 procesos.
- **Los precios en vivo:** `flask precios-en-vivo` actualiza los precios cada pocos segundos y revisa órdenes límite, stops y alertas.
- **Las tareas de fondo:** envía los correos pendientes y ejecuta las compras automáticas cada 5 minutos (y actualiza precios como respaldo), y el día 1 de cada mes cobra la comisión del mes anterior.
- **Caddy**, que obtiene y renueva el certificado HTTPS solo.

El primer administrador crea al resto del equipo desde Ajustes → Usuarios del equipo.

### Respaldos

```bash
docker compose exec app flask --app financiera respaldar /datos/respaldo-$(date +%F).db
```

Programa este comando todos los días y copia el archivo fuera del servidor (otro proveedor o almacenamiento externo), junto con la carpeta `/datos/documentos` del legajo. Prueba restaurar un respaldo al menos una vez por mes.

### Comandos útiles

| Comando | Qué hace |
|---|---|
| `flask --app financiera crear-admin` | Crea el primer usuario de Administración |
| `flask --app financiera migrar` | Aplica las migraciones pendientes (también se hace al arrancar) |
| `flask --app financiera precios-en-vivo` | Mantiene los precios al día cada `VIVO_SEGUNDOS` (servicio aparte) |
| `flask --app financiera actualizar-precios` | Trae los precios una vez de la fuente configurada |
| `flask --app financiera cobrar-comisiones [--periodo AAAA-MM]` | Cobra la comisión del mes (por defecto, el anterior) |
| `flask --app financiera ejecutar-planes` | Ejecuta las compras automáticas cuya fecha llegó |
| `flask --app financiera enviar-correos` | Envía los avisos por correo pendientes |
| `flask --app financiera verificar-bitacora` | Comprueba que nadie alteró la bitácora |
| `flask --app financiera respaldar destino.db` | Copia consistente de la base en caliente |
| `flask --app financiera enviar-push` | Envía las notificaciones push pendientes (el servicio de precios en vivo ya lo hace en cada vuelta) |
| `flask --app financiera noticias-importar URL --fuente "Medio"` | Importa en revisión los artículos de un canal RSS o Atom |
| `flask --app financiera noticias-programadas` | Importa las fuentes registradas que ya cumplieron su frecuencia (el servicio de precios en vivo también lo hace) |
| `flask --app financiera reservas-corte` | Genera un corte de la prueba de pasivos con los saldos de ese momento (conviene uno por mes) |
| `flask --app financiera vigilar` | Revisa el estado del sistema (incluida la bitácora) y avisa a Administración si algo empeoró; sale con código 2 si hay una falla |

### Conectar Binance

Empieza siempre por la **red de pruebas** (dinero ficticio):

1. Entra en https://testnet.binance.vision con tu cuenta de GitHub y genera una clave de API (HMAC).
2. En el `.env`: `EJECUCION=binance`, `BINANCE_API_KEY=…`, `BINANCE_API_SECRET=…`. `BINANCE_URL` ya apunta a la red de pruebas por defecto.
3. Reinicia y entra en **Ajustes → Ejecución → Probar ahora**. Haz aportes y retiros de prueba y revisa los tramos.

Para operar con dinero real, en Binance crea una clave **solo con permiso de Spot**, con los **retiros deshabilitados** y **restringida a la IP del servidor**, y cambia `BINANCE_URL=https://api.binance.com`. La pantalla de Ejecución verifica esas tres condiciones y marca en rojo la que falte. Usa una cuenta de empresa verificada y dedicada solo a la financiera.

### Configuración

Todas las opciones están comentadas en `.env.example`. Las principales:

| Variable | Para qué |
|---|---|
| `SECRET_KEY` | Firma las sesiones. Obligatoria en producción. |
| `EXIGIR_2FA_EQUIPO` | Obliga al equipo a usar la verificación en dos pasos (por defecto sí en producción). |
| `UMBRAL_ORIGEN_FONDOS_USD`, `UMBRAL_DOBLE_FIRMA_USD` | Montos a partir de los cuales se exige el origen de los fondos y la doble firma. |
| `PRECIO_MAX_MINUTOS` | Antigüedad máxima de un precio para ejecutar operaciones. |
| `INSTRUCCIONES_DEPOSITO` | Datos bancarios que ve el cliente al aportar. |
| `PYG_MARGEN_MAX_PCT` | Diferencia máxima permitida entre el tipo de cambio de depósito y el de retiro (por defecto 5 %). |
| `ENVIO_MAX_DIA_USD`, `ENVIO_AVISO_USD` | Límite diario de envíos por cliente y monto desde el que se avisa a Cumplimiento. |
| `ORDEN_MAXIMA_USD` | Monto máximo de cada compra o venta que hace el cliente por su cuenta. |
| `EJECUCION` | `simulado` (por defecto) o `binance`. |
| `BINANCE_API_KEY`, `BINANCE_API_SECRET`, `BINANCE_URL` | Clave de API y dirección (red de pruebas por defecto; `https://api.binance.com` para operar en real). |
| `FUENTE_PRECIOS` | `binance`, `coingecko` o `simulada` (solo demostración). Por defecto, Binance si se ejecuta en Binance. |
| `VIVO_SEGUNDOS` | Segundos entre actualizaciones de precios en vivo (3 por defecto; con CoinGecko, mínimo 20). |
| `OFICINA_DIRECCION` | Si se carga, habilita depósitos y retiros en efectivo en esa dirección. |
| `DEPOSITO_USDT_DIRECCION`, `DEPOSITO_USDT_RED` | Si se carga la dirección, habilita depósitos en USDT por esa red. |
| `COMISION_EXCHANGE_PCT` | Comisión por orden que se muestra al operar con Binance (0,1 por defecto). |
| `COMISION_ANUAL_PCT` | Comisión de gestión anual en porcentaje (0 la desactiva). |
| `SMTP_HOST`, `SMTP_USUARIO`, `SMTP_CLAVE`, `SMTP_REMITENTE` | Servidor de correo para los avisos. Sin `SMTP_HOST` los avisos solo se ven en el portal. |
| `URL_PUBLICA` | Dirección del sistema, para los enlaces de los correos y el pie de los estados de cuenta. |
| `DOCUMENTO_MAX_MB` | Tamaño máximo de cada documento del legajo. |
| `FOTOS_DIR` | Carpeta privada donde se guardan las fotos de perfil (fuera de la carpeta pública). |
| `VAPID_PRIVADA` (o `VAPID_PRIVADA_FILE`), `VAPID_CONTACTO` | Claves para firmar las notificaciones push (PEM de curva P-256) y contacto para los servicios push. Sin clave, la plataforma genera una y la guarda cifrada. |
| `WEBAUTHN_RP_ID` | Dominio para las passkeys (por defecto, el de `URL_PUBLICA`). Si cambia el dominio, las passkeys existentes dejan de servir. |
| `RETIRO_REQUIERE_CUENTA` | `1` (por defecto): los retiros por transferencia o USDT van a una cuenta registrada a nombre del cliente. `0` vuelve al comportamiento anterior. |
| `CUENTA_RETIRO_ESPERA_HORAS` | Horas desde que se registra una cuenta de retiro hasta que se puede usar (24 por defecto). |
| `RETIRO_USDT_REDES` | Redes en las que la casa paga USDT, separadas por comas (`TRON`, `ETH`, `BSC`). Vacío: no se ofrecen retiros en USDT. |
| `BANCOS` | Lista de bancos elegibles para las cuentas de retiro, separada por comas. Vacío: el cliente escribe el nombre. |
| `SOPORTE_OBJETIVO_MIN` | Objetivo interno de primera respuesta del soporte, en minutos (240 por defecto). |
| `CONTROL_DUAL` | `1` (por defecto): límites, altas y bajas del equipo y cobro de comisiones necesitan la aprobación de otra persona. |
| `TRANSFERENCIAS_REALES` | `0` (por defecto): las transferencias a bancos y billeteras externas son solo una demostración. Se activa únicamente con un proveedor de pagos autorizado. |

### Prueba de carga

Con una base de demostración (`flask sembrar-demo`) se arma una base grande y se mide cada pantalla:

```bash
DEMO_DB=/ruta/demo.db CARGA_DIR=/tmp/carga python scripts/carga/sembrar.py   # 3.000 clientes sintéticos
CARGA_DIR=/tmp/carga python scripts/carga/medir.py 3                          # mediana, máximo y consultas por pantalla
CARGA_DIR=/tmp/carga python scripts/carga/concurrencia.py                     # escrituras y lecturas a la vez
```

No reemplaza una prueba de carga externa sobre el servidor real (con gunicorn y HTTPS), que sigue pendiente.

### Pruebas

```bash
pip install pytest
python -m pytest
```

---

## Antes de operar con dinero real

El sistema registra y controla las operaciones, pero hay piezas del negocio que no puede resolver el software:

1. **Figura legal y autorizaciones.** Recibir dinero del público para invertirlo puede requerir autorización de la Superintendencia de Valores del BCP. Además rigen las obligaciones antilavado de Seprelad y el reporte de operaciones con criptoactivos a la DNIT (RG 47/2026). Confírmalo con un abogado local antes de abrir al público.
2. **Custodia en Binance.** Las órdenes se ejecutan en Binance y el dinero de todos los clientes queda en una sola cuenta de la empresa (cuenta ómnibus); el detalle por cliente vive en el libro. Eso exige conciliar a diario, proteger la cuenta (2FA, clave sin retiros, IP restringida) y evaluar con un abogado el riesgo de custodiar en un exchange extranjero sin regulación local específica.
3. **Banco.** La conciliación incluye el saldo en dólares, pero se carga a mano desde el extracto; no hay conexión con el banco.
4. **Verificación de identidad.** El legajo y la revisión son manuales. Para volumen conviene integrar un proveedor de verificación con prueba de vida.
5. **Contrato y textos legales.** El texto de condiciones y el aviso de riesgos del portal es un punto de partida: un abogado tiene que adaptarlo a tu figura legal antes de usarlo.
6. **Escala.** SQLite rinde bien con un solo servidor y miles de clientes. Para más servidores conviene migrar a PostgreSQL.
7. **Revisión externa.** Antes de lanzar, una auditoría de seguridad hecha por terceros, como una prueba de penetración.
8. **Prueba de reservas.** La prueba de pasivos publica lo que se debe a los clientes según el libro; para que sea una prueba de reservas completa hay que publicar también los activos en custodia (bancos y billeteras) con evidencia verificable, idealmente revisada por un auditor.
9. **Reporte de operación sospechosa.** El expediente que arma la plataforma es un borrador interno; el formato, el canal y los plazos los define SEPRELAD.

## Créditos

La tipografía es [Inter](https://rsms.me/inter/), de Rasmus Andersson, con licencia SIL Open Font License 1.1 (ver `financiera/static/fonts/LICENCIA-Inter.txt`). Va incluida en la aplicación para no depender de servicios externos.
