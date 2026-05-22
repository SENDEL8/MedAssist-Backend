# MedAssist API — Backend

Backend de la app MedAssist, un asistente medico personal con autenticacion segura, verificacion de email, consultas medicas con IA, analisis de examenes de laboratorio y recordatorios de medicamentos.

## Stack

| Componente | Tecnologia |
|---|---|
| Framework | FastAPI (Python 3.11+) |
| Base de datos | PostgreSQL 16 |
| ORM | SQLModel + Alembic |
| Auth | JWT (PyJWT) + Bcrypt + Refresh tokens |
| Verificacion email | SMTP (Gmail) + codigos de 6 digitos |
| Validacion | Pydantic v2 |
| IA Texto | Groq (Structured Outputs / JSON Mode) |
| IA Vision | Gemini 2.0 Flash (OCR + analisis) |
| Tests | Pytest + TestClient |
| Observabilidad | Sentry + Python Logging + Request ID |
| Resiliencia | Tenacity (retry con backoff exponencial) |

## Requisitos

- Python 3.11+
- PostgreSQL 16 (local o Docker)
- pip o venv

## Instalacion

```bash
cd backend

# Crear entorno virtual
python -m venv venv
.\venv\Scripts\activate   # Windows
source venv/bin/activate  # Linux/Mac

# Instalar dependencias
pip install -r requirements.txt

# Copiar y configurar variables de entorno
cp .env.example .env
```

## Configuracion

Edita `.env` con tus credenciales:

```env
DATABASE_USER=postgres
DATABASE_PASS=tu_password
DATABASE_NAME=medassist
DATABASE_HOST=localhost
DATABASE_PORT=5432

# Generar con: python -c "import secrets; print(secrets.token_urlsafe(32))"
SECRET_KEY=tu_clave_secreta_de_al_menos_32_caracteres

ALLOWED_ORIGINS=http://localhost:8081,http://localhost:3000

# API de IA (Groq) - Consultas de texto
IA_API_KEY=tu_groq_api_key
AI_MODEL=llama-3.1-8b-instant

# API de Vision (Gemini) - Analisis de examenes
GEMINI_API_KEY=tu_gemini_api_key
VISION_MODEL=gemini-2.0-flash

# SMTP para verificacion de email (Gmail)
SMTP_EMAIL=tu_correo@gmail.com
SMTP_PASSWORD=tu_app_password_de_google

# Sentry (opcional)
SENTRY_DSN=
```

### Configurar SMTP (Gmail)

1. Activa la **verificacion en 2 pasos** en tu cuenta de Google
2. Genera una **contrasena de aplicacion** en [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
3. Usa esa contrasena de 16 caracteres (sin espacios) en `SMTP_PASSWORD`

## Base de datos

### Opcion 1: Docker (recomendado)

```bash
docker compose up -d
```

### Opcion 2: PostgreSQL local

```bash
psql -U postgres -c "CREATE DATABASE medassist;"
```

## Migraciones (Alembic)

**Obligatorio antes de usar la API en produccion:**

```bash
# Aplicar migraciones
alembic upgrade head

# Ver estado actual
alembic current

# Crear nueva migracion tras cambiar modelos
alembic revision --autogenerate -m "descripcion del cambio"
```

## Ejecucion

```bash
# Para desarrollo local
uvicorn app.main:app --reload

# Para acceso desde telefono/dispositivos en la red
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

La API estara en `http://localhost:8000`.

- **Documentacion Swagger:** `http://localhost:8000/docs`
- **Health check:** `http://localhost:8000/health`
- **Readiness probe:** `http://localhost:8000/health/ready`

## Estructura

```
backend/
├── app/
│   ├── api/
│   │   ├── v1/
│   │   │   ├── auth.py       # Auth + verificacion email
│   │   │   ├── medical.py    # Endpoints de consulta medica
│   │   │   └── labs.py       # Endpoints de analisis de examenes
│   │   └── deps.py           # Dependencias (auth, db, rate limit)
│   ├── core/
│   │   ├── config.py         # Variables de entorno
│   │   ├── database.py       # Conexion a PostgreSQL
│   │   ├── security.py       # JWT + Bcrypt + Refresh tokens
│   │   └── email.py          # Servicio de email SMTP
│   ├── models/
│   │   ├── user.py           # Modelo de usuario + validaciones
│   │   ├── consultation.py   # Modelos de consulta medica
│   │   ├── lab_exam.py       # Modelos de examenes de laboratorio
│   │   ├── verification_code.py  # Codigos de verificacion
│   │   └── login_attempt.py  # Intentos fallidos de login
│   ├── services/
│   │   ├── ai_service.py     # Servicio de IA (consultas texto - Groq)
│   │   └── vision_service.py # Servicio de vision (examenes - Gemini)
│   └── main.py               # Punto de entrada + middleware + excepciones
├── alembic/                  # Migraciones de base de datos
├── uploads/                  # Imagenes de examenes subidos
├── tests/
│   ├── conftest.py           # Fixtures compartidas
│   ├── test_auth.py          # Tests de autenticacion
│   ├── test_medical.py       # Tests de consultas medicas
│   └── test_labs.py          # Tests de examenes de laboratorio
├── docker-compose.yml        # PostgreSQL container
└── requirements.txt
```

## Endpoints

### Autenticacion

| Metodo | Path | Descripcion | Auth |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | Registrar nuevo usuario (envia codigo por email) | No |
| `POST` | `/api/v1/auth/verify-email` | Verificar email con codigo de 6 digitos | No |
| `POST` | `/api/v1/auth/resend-code` | Reenviar codigo de verificacion | No |
| `POST` | `/api/v1/auth/login` | Inicio de sesion (requiere email verificado) | No |
| `POST` | `/api/v1/auth/refresh` | Renovar token de acceso | No (refresh token) |
| `GET` | `/api/v1/auth/me` | Perfil del usuario | Si (Bearer) |

### Consultas Medicas

| Metodo | Path | Descripcion | Auth |
|---|---|---|---|
| `POST` | `/api/v1/medical/consultation` | Enviar consulta con sintomas | Si (Bearer) |
| `GET` | `/api/v1/medical/consultations` | Historial de consultas | Si (Bearer) |

### Analisis de Examenes

| Metodo | Path | Descripcion | Auth |
|---|---|---|---|
| `POST` | `/api/v1/labs/analyze` | Analizar imagen de examen | Si (Bearer) |
| `GET` | `/api/v1/labs/history` | Historial de examenes | Si (Bearer) |

### Ejemplos

**Registro:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "Password1!", "full_name": "Juan Perez"}'
```

**Verificar email:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/verify-email \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "code": "123456"}'
```

**Login:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "Password1!"}'
```

**Consulta medica:**
```bash
curl -X POST http://localhost:8000/api/v1/medical/consultation \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <token>" \
  -d '{
    "age": 30,
    "gender": "Masculino",
    "temperature": 37.2,
    "heart_rate": 75,
    "symptoms": ["Fiebre", "Tos", "Fatiga"],
    "description": "Me siento mal desde hace 2 dias"
  }'
```

**Analizar examen:**
```bash
curl -X POST http://localhost:8000/api/v1/labs/analyze \
  -H "Authorization: Bearer <token>" \
  -F "file=@examen.jpg"
```

## Flujo de Verificacion de Email

1. Usuario se registra → se crea cuenta con `is_verified = false`
2. Se genera codigo de 6 digitos y se envia por email
3. Usuario ingresa codigo en `/verify-email`
4. Si el codigo es valido y no expiro → `is_verified = true`, se devuelven tokens JWT
5. Si expiro → usuario puede solicitar reenvio con `/resend-code`
6. Login requiere `is_verified = true`, si no → error 403

**Notas:**
- Codigo expira en 10 minutos
- Si un usuario no verificado intenta registrarse de nuevo, se elimina la cuenta pendiente y se crea una nueva
- Cuentas verificadas no pueden ser reemplazadas (error 409)

## Validaciones

### Contrasena
- Minimo 8 caracteres
- Al menos una mayuscula
- Al menos una minuscula
- Al menos un numero
- Al menos un caracter especial (`!@#$%^&*()_+-=[]{}|;:,.<>?`)

### Email
- Formato valido (Pydantic `EmailStr`)
- Unico en la base de datos
- Se normaliza a minusculas

### Genero
- Acepta: `Masculino`, `Femenino`, `m`, `f`, `male`, `female`, `hombre`, `mujer`, `varon`
- Se normaliza automaticamente a `Masculino` o `Femenino`

### Signos vitales
- Temperatura: 34.0 — 43.0 °C
- Frecuencia cardiaca: 30 — 220 BPM
- Presion sistolica: 70 — 260 mmHg (opcional)
- Presion diastolica: 40 — 160 mmHg (opcional)

### Imagenes de examenes
- Solo formatos JPEG, PNG
- Validacion por magic bytes (no por Content-Type del cliente)
- Tamano maximo: 10 MB
- Proteccion contra path traversal en nombres de archivo

## Seguridad

- **Hashing:** Bcrypt con 12 rounds
- **Tokens:** JWT con access tokens de 24h + refresh tokens de 7 dias
- **Verificacion email:** Codigo de 6 digitos con expiracion de 10 min
- **Refresh automatico:** El cliente reintentara con refresh token al recibir 401
- **CORS:** Origenes configurables via `ALLOWED_ORIGINS`
- **Errores:** Mensajes genericos, sin detalles internos
- **Aislamiento:** Cada usuario solo ve sus propias consultas
- **Prompt sanitization:** Input de usuario sanitizado antes de enviar a IA
- **Rate limiting:** Por usuario_id (no por IP, seguro detras de NAT)
- **Request ID:** UUID unico por request, incluido en header `X-Request-ID` y logs
- **Nombre de usuario:** HTML stripping en `full_name` para prevenir XSS
- **Bloqueo de cuenta:** Tras 5 intentos fallidos de login por dia

## Arquitectura de IA

### Doble modelo

| Servicio | Modelo | Uso |
|---|---|---|
| `ai_service.py` | Groq (llama-3.1-8b-instant) | Consultas de texto con sintomas |
| `vision_service.py` | Gemini 2.0 Flash | Analisis de imagenes de examenes |

### Patrones comunes
- **Singleton:** Clientes de IA reutilizados entre requests
- **Retry:** Tenacity con backoff exponencial (2 intentos max)
- **JSON Mode:** Respuestas estructuradas forzadas
- **Validacion:** Pydantic parsea y valida cada respuesta

## Base de Datos

### Tablas

| Tabla | Descripcion |
|---|---|
| `users` | Usuarios con `is_verified` |
| `login_attempts` | Control de intentos fallidos por dia |
| `verification_codes` | Codigos de verificacion con expiracion |
| `consultations` | Consultas medicas con resumen, nivel y recomendacion |
| `lab_exams` | Examenes con valores extraidos y resumen de IA |

## Produccion

### HTTPS (OBLIGATORIO)

Todos los datos medicos deben transmitirse cifrados. Nunca uses HTTP en produccion.

**Opcion 1: Caddy (recomendado)**
```bash
# Caddyfile
api.medassist.com {
    reverse_proxy localhost:8000
}
```
Caddy obtiene certificados TLS automaticamente con Let's Encrypt.

**Opcion 2: Nginx + Certbot**
```nginx
server {
    listen 443 ssl http2;
    server_name api.medassist.com;

    ssl_certificate /etc/letsencrypt/live/api.medassist.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.medassist.com/privkey.pem;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Variables de entorno para produccion

```env
# Base de datos (obligatorio)
DATABASE_URL=postgresql+psycopg://user:pass@db-host:5432/medassist

# JWT (obligatorio, minimo 32 caracteres)
SECRET_KEY=genera_con_python_secrets

# CORS (obligatorio, tu dominio HTTPS)
ALLOWED_ORIGINS=https://tu-dominio.com,https://app.tu-dominio.com

# IA (obligatorio)
IA_API_KEY=tu_groq_api_key
AI_MODEL=llama-3.1-8b-instant

# Vision IA (obligatorio para analisis de examenes)
GEMINI_API_KEY=tu_gemini_api_key
VISION_MODEL=gemini-2.0-flash

# SMTP para verificacion de email (obligatorio)
SMTP_EMAIL=tu_correo@gmail.com
SMTP_PASSWORD=tu_app_password_de_google

# Uploads (opcional, default: ./uploads/lab_exams)
UPLOAD_DIR=/var/data/medassist/uploads

# Rate limiting
RATE_LIMIT_CALLS=5
RATE_LIMIT_PERIOD=60
VISION_RATE_LIMIT_CALLS=3
VISION_RATE_LIMIT_PERIOD=60

# Sentry (recomendado)
SENTRY_DSN=https://tu-sentry-dsn
```

### Despliegue recomendado

1. **Base de datos:** PostgreSQL gestionado (AWS RDS, Supabase, Railway)
2. **Backend:** Docker container + reverse proxy con TLS
3. **Mobile:** Expo EAS Build con `EXPO_PUBLIC_API_URL=https://tu-api.com`
4. **Uploads:** Volumen persistente o S3-compatible storage
5. **Monitoreo:** Sentry para errores, logs estructurados con Request ID

### Flujo de deploy completo

```bash
# 1. Clonar repo en servidor
git clone <repo> && cd medassist-ai/backend

# 2. Configurar variables
cp .env.example .env  # Editar con valores de produccion

# 3. Levantar PostgreSQL
docker compose up -d

# 4. Aplicar migraciones
alembic upgrade head

# 5. Iniciar API (con gunicorn en produccion)
gunicorn app.main:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000

# 6. Configurar Caddy/Nginx como reverse proxy con TLS
```

## Tests

```bash
# Ejecutar todos los tests
pytest tests/ -v

# Con coverage
pytest tests/ -v --cov=app

# Un archivo especifico
pytest tests/test_auth.py -v
```

55 tests pasando. SQLite en memoria para aislamiento total entre tests.

## Proximos pasos

- [ ] Recuperacion de contrasena por email
- [ ] Paginacion con cursor en endpoints de historial
- [ ] Soporte offline en mobile
- [ ] Tests unitarios para mobile
- [ ] Integracion con S3 para almacenamiento de imagenes
- [ ] Guardar imagen subida en examenes de laboratorio
