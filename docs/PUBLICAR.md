# Publicar la tienda en internet (PythonAnywhere, gratis)

Resultado: la tienda queda en `https://TUUSUARIO.pythonanywhere.com`, funcionando aunque tu computador esté apagado.
En todos los pasos reemplaza **TUUSUARIO** por tu nombre de usuario de PythonAnywhere.

## 0. Preparar el paquete (en tu computador)

El archivo `publicar/tienda_upec.zip` contiene el código, las fotos y una copia de la base de datos.
No incluye el entorno virtual, los respaldos ni los comprobantes privados.

## 1. Crear la cuenta

1. Entra a <https://www.pythonanywhere.com> → **Pricing & signup** → **Create a Beginner account** (gratis).
2. Confirma tu correo.

## 2. Subir el paquete

1. Pestaña **Files** → botón **Upload a file** → elige `tienda_upec.zip`.
2. Pestaña **Consoles** → **Bash**. En la consola negra escribe:

```bash
unzip -q tienda_upec.zip
cd tienda_upec
python3.13 -m venv ~/.virtualenvs/tienda
source ~/.virtualenvs/tienda/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

La última línea imprime una **clave secreta**: cópiala, la usarás en el paso 3. Si `python3.13` no existe, usa `python3.12`.

## 3. Crear la aplicación web

1. Pestaña **Web** → **Add a new web app** → **Next** → **Manual configuration** → **Python 3.13** (la misma del paso 2).
2. En la sección **Code**:
   - **Source code:** `/home/TUUSUARIO/tienda_upec`
   - **Working directory:** `/home/TUUSUARIO/tienda_upec`
3. En **Virtualenv:** `/home/TUUSUARIO/.virtualenvs/tienda`
4. Haz clic en el enlace del **WSGI configuration file**, borra todo su contenido y pega:

```python
import os
import sys

ruta = '/home/TUUSUARIO/tienda_upec'
if ruta not in sys.path:
    sys.path.insert(0, ruta)

os.environ['DJANGO_SETTINGS_MODULE'] = 'perecederos_project.settings'
os.environ['DJANGO_DEBUG'] = '0'
os.environ['DJANGO_SECRET_KEY'] = 'PEGA_AQUI_LA_CLAVE_DEL_PASO_2'
os.environ['DJANGO_ALLOWED_HOSTS'] = 'TUUSUARIO.pythonanywhere.com'
os.environ['DJANGO_CSRF_TRUSTED_ORIGINS'] = 'https://TUUSUARIO.pythonanywhere.com'

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

   Guarda con **Save**.
5. En **Static files** agrega dos filas:

| URL | Directory |
|---|---|
| `/static/` | `/home/TUUSUARIO/tienda_upec/staticfiles` |
| `/media/` | `/home/TUUSUARIO/tienda_upec/media` |

   La carpeta `privado` (comprobantes de pago) **no** se agrega: solo se sirve a usuarios autorizados.
6. En **Security** activa **Force HTTPS**.
7. Arriba, botón verde **Reload**.

Abre `https://TUUSUARIO.pythonanywhere.com`. Los códigos QR usan esta dirección automáticamente.

## 4. Mantenimiento

- **Cuenta gratuita:** una vez al mes entra a la pestaña **Web** y pulsa **Run until 1 month from today**, o la tienda se apaga (PythonAnywhere avisa por correo una semana antes).
- **Ver errores:** pestaña **Web** → **Error log**.
- **Actualizar el código:** sube los archivos cambiados (o un nuevo zip), luego en la consola Bash
  `cd ~/tienda_upec && source ~/.virtualenvs/tienda/bin/activate && python manage.py migrate && python manage.py collectstatic --noinput`
  y pulsa **Reload**.
- **Contraseñas:** en la consola Bash, `python manage.py changepassword admin`.
- **Datos simulados:** antes de usar la tienda con clientes reales, bórralos con `python manage.py generar_datos_demo --borrar`.
- **Limitación del plan gratuito:** no permite conexiones salientes a cualquier sitio; la integración con Odoo requerirá un plan pagado
  o que el servidor de Odoo esté en la lista permitida de PythonAnywhere.
