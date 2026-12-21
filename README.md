# JobFinder

Aplicación de escritorio hecha en Python para buscar ofertas de trabajo en varias páginas a la vez, filtrarlas bien y llevar un control básico de las que guardas o a las que te postulas.

La empecé porque estaba buscando trabajo remoto / part-time y terminé con varios scripts sueltos de Python para distintas bolsas. Al final junté todo en una sola app local con **FastAPI**, **SQLite** y **pywebview** para no tener que editar código cada vez que cambio un filtro.

![Vista del buscador](docs/buscador.png)

![Vista de fuentes](docs/fuentes.png)

## Qué hace

- **Busca en 29 fuentes** desde un solo sitio (APIs públicas como Remotive, Himalayas, Jobicy, RemoteOK, Get on Board; feeds RSS como We Work Remotely o Python.org; ATS públicos de Greenhouse, Lever y Ashby; portales de LATAM/España; y LinkedIn/Indeed/Glassdoor con `python-jobspy`).
- **Selector de fuentes con chequeo de estado:** puedes marcar qué páginas usar. Si una página no responde o bloquea la conexión, se pone en gris y no deja marcarla hasta que vuelva a funcionar.
- **Filtros rápidos:** palabras clave (con modo excluyente o normal y palabras a excluir), fecha de publicación (`24h`, `48h`, `72h`, `7d`), horario (`Part-Time`, `Flexible`, `Full-Time`, `Contrato`, `Fin de semana`), modalidad (`Remoto`, `Híbrido`, `En sitio`, revisando también la descripción), idioma, región y países (con sub-regiones para Estados Unidos).
- **Detección de tecnologías:** intenta separar bien cosas como `C`, `C++`, `C#`, `.NET` o `Java` vs `JavaScript` para que no se mezclen resultados.
- **Tracker local en SQLite:** cada oferta se despliega hacia abajo para leer la descripción y marcarla como guardada, postulada, en seguimiento o descartada, con nota opcional y fecha automática. También permite guardar presets y exportar a CSV o Markdown.

## Cómo instalar y ejecutar

### En Linux / macOS
```bash
git clone https://github.com/MaLeonJ/jobfinder.git
cd jobfinder
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

./jobfinder.sh
```
Si solo quieres probar la interfaz sin esperar a que busque en internet:
```bash
./jobfinder.sh --demo
```

### En Windows
1. Instala Python 3.11 o 3.12 (marcando **"Add python.exe to PATH"**).
2. Descarga el proyecto y haz doble clic en `jobfinder.bat` (la primera vez crea el entorno virtual e instala todo solo; en Windows usa Edge WebView2 así que no baja PyQt6).

### Pruebas
```bash
pytest -v
```

## Por qué a veces falla alguna página y cómo arreglarlo

Algunas bolsas de empleo cambian su web o ponen límites si haces muchas búsquedas seguidas. Por eso el programa prueba cada fuente y desactiva en gris las que fallen para no trabar el resto:

- **LinkedIn / Indeed / Glassdoor / ZipRecruiter (`429` o `403`):** suelen bloquear temporalmente si lanzas varias búsquedas seguidas desde la misma IP. Suele bastar con esperar unos minutos o actualizar `python-jobspy` (`pip install -U python-jobspy`).
- **Portales HTML (Computrabajo, Adzuna, Chiletrabajos, InfoEmpleo):** si alguno empieza a traer 0 ofertas, probablemente cambió una clase CSS de su página. Los selectores están en `app/scrapers/latam_es.py`.
- **APIs públicas y ATS (Remotive, Himalayas, Greenhouse, Lever, Ashby):** son las más estables. Si quieres sumar empresas en Greenhouse/Lever/Ashby solo agregas su nombre en `app/scrapers/ats_direct.py`. Si alguna cierra su API pública (como pasa a veces con The Muse), quedará en gris automáticamente.
- **Reddit:** por defecto usa ArcticShift para no pedir claves, pero si ese servidor está caído (`HTTP 530`) puedes usar tu propia app gratuita de Reddit configurando estas variables antes de abrir el programa:
  ```bash
  export REDDIT_CLIENT_ID="tu_client_id"
  export REDDIT_CLIENT_SECRET="tu_client_secret"
  python run.py
  ```

## Créditos y licencias

Este proyecto usa librerías open-source y está hecho con fines personales y de aprendizaje:

- **[JobSpy (`python-jobspy`)](https://github.com/speedyapply/JobSpy)** por Cullen Watson — bajo licencia **MIT**. Se utiliza como dependencia externa para consultar LinkedIn, Indeed, Google Jobs, Glassdoor y ZipRecruiter.
- **FastAPI**, **pywebview**, **BeautifulSoup4**, **curl_cffi** y **SQLite**.

La base de datos local (`data/`), exportaciones y archivos `.env` están en `.gitignore` para no subir información personal.

## Licencia

MIT — ver [LICENSE](LICENSE).
