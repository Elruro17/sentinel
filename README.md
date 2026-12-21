# Sentinel

**Observatorio sísmico experimental de Panamá / Experimental seismic observatory for Panama**

Sentinel reúne catálogos del Instituto de Geociencias de la Universidad de Panamá (IGC) y del USGS. Permite explorar eventos en un mapa, filtrar por magnitud y profundidad y visualizar hipocentros y agrupaciones en 3D. Los módulos de investigación sirven para explorar hipótesis. El proyecto no predice sismos de manera validada, no emite alertas oficiales y no está diseñado para tomar decisiones de emergencia.

Sentinel brings together earthquake catalogs from Panama's IGC and the USGS. It supports map exploration, filtering, and 3D visualization of hypocenters and clusters. Research modules are experimental. This is not a validated earthquake prediction system or an operational warning service.

## Inicio local / Local setup

En un contexto de Docker dedicado al desarrollo / In your own development Docker context:

    cp .env.example .env
    docker compose up --build

Abre / Open http://127.0.0.1:3217 (API: http://127.0.0.1:8000/docs). Los puertos solo escuchan localmente. Compose crea una base SQLite nueva; no importa datos anteriores. No se necesita un perfil de Colima específico.

Without Docker: install backend/requirements.txt with Python 3.12 and run python start_local.py from backend/. Separately, run npm ci and npm run dev from frontend/ with Node.js 24.

## Credenciales e IA opcional / Credentials and optional AI

El mapa y el análisis local no requieren claves de IA. Para habilitar la administración inicial, configura un ADMIN_EMAIL propio, un JWT_SECRET_KEY aleatorio de al menos 32 caracteres y ADMIN_SETUP_ENABLED=true. Reinicia el backend, completa el alta desde la página local y desactiva el modo de alta. Para proveedores de IA, usa tus claves en el panel de administración y un AI_CREDENTIAL_SECRET propio, distinto y de al menos 32 caracteres. No versiones tu archivo .env ni exportes la base local.

AI is optional. Use your own credentials in the admin UI and keep your environment file and database private. Review security and source terms before operating a public instance.

## Contribuir / Contributing

Una primera contribución útil es evaluar un método experimental frente a una línea base sencilla con catálogos históricos, separando entrenamiento y evaluación por fecha, y documentar incertidumbre y falsos positivos.

Useful starting points include reproducible historical evaluation, baseline comparisons, uncertainty reporting, and data provenance. See the [USGS explanation of earthquake prediction](https://www.usgs.gov/faqs/can-you-predict-earthquakes).

- Backend: run python -m pytest -q from backend/.
- Frontend: run node --test tests/subsurface.test.mjs from frontend/.
- Fuentes y atribución / Data and attribution: [DATA_SOURCES.md](DATA_SOURCES.md).

## Licencia / License

MIT. See [LICENSE](LICENSE). External data and dependencies retain their own terms.
