# MedAssist API — Backend

Backend de la app MedAssist, un asistente medico personal con autenticacion segura, consultas medicas con IA y recordatorios de medicamentos.

## Stack

| Componente | Tecnologia |
|---|---|
| Framework | FastAPI (Python 3.11+) |
| Base de datos | PostgreSQL 16 |
| ORM | SQLModel |
| Auth | JWT (PyJWT) + Bcrypt |
| Validacion | Pydantic v2 |
| IA | Groq (Structured Outputs / JSON Mode) |
| Tests | Pytest + httpx |
| Observabilidad | Sentry + Python Logging |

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

# API de IA (Groq)
GROQ_API_KEY=tu_api_key
GROQ_MODEL=llama-3.1-70b-versatile

# Sentry (opcional)
SENTRY_DSN=
```

## Base de datos

### Opcion 1: Docker (recomendado)

```bash
docker-compose up -d
```

### Opcion 2: PostgreSQL local

```bash
# Crear la base de datos
psql -U postgres -c "CREATE DATABASE medassist;"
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

## Estructura

```
backend/
├── app/
│   ├── api/
│   │   ├── v1/
│   │   │   ├── auth.py       # Endpoints de autenticacion
│   │   │   └── medical.py    # Endpoints de consulta medica
│   │   └── deps.py           # Dependencias (auth, db)
│   ├── core/
│   │   ├── config.py         # Variables de entorno
│   │   ├── database.py       # Conexion a PostgreSQL
│   │   └── security.py       # JWT + Bcrypt
│   ├── models/
│   │   ├── user.py           # Modelo de usuario
│   │   └── consultation.py   # Modelos de consulta
│   ├── services/
│   │   └── ai_service.py     # Servicio de IA (prompts, validacion)
│   └── main.py               # Punto de entrada
├── alembic/                  # Migraciones de base de datos
├── tests/
│   └── test_auth.py          # Tests de autenticacion
├── docker-compose.yml        # PostgreSQL container
└── requirements.txt
```

## Endpoints

### Autenticacion

| Metodo | Path | Descripcion | Auth |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | Registrar nuevo usuario | No |
| `POST` | `/api/v1/auth/login` | Inicio de sesion | No |
| `GET` | `/api/v1/auth/me` | Perfil del usuario | Si (Bearer) |

### Consultas Medicas

| Metodo | Path | Descripcion | Auth |
|---|---|---|---|
| `POST` | `/api/v1/medical/consultation` | Enviar consulta con sintomas | Si (Bearer) |
| `GET` | `/api/v1/medical/consultations` | Historial de consultas | Si (Bearer) |

### Ejemplos

**Registro:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "Password1", "full_name": "Juan Perez"}'
```

**Login:**
```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "Password1"}'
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

**Historial:**
```bash
curl http://localhost:8000/api/v1/medical/consultations \
  -H "Authorization: Bearer <token>"
```

## Validaciones

### Contrasena
- Minimo 8 caracteres
- Al menos una mayuscula
- Al menos una minuscula
- Al menos un numero

### Email
- Formato valido (Pydantic `EmailStr`)
- Unico en la base de datos
- Se normaliza a minusculas

### Signos vitales
- Temperatura: 34.0 — 43.0 °C
- Frecuencia cardiaca: 30 — 220 BPM
- Presion sistolica: 70 — 260 mmHg (opcional)
- Presion diastolica: 40 — 160 mmHg (opcional)

### Respuesta de IA
- Validada con Pydantic (Structured Outputs)
- Campos obligatorios: `resumen`, `nivel_atencion`, `recomendacion`, `advertencia`
- Si falta algun campo, se registra el error en logs

## Seguridad

- **Hashing:** Bcrypt con 12 rounds
- **Tokens:** JWT con expiracion de 24 horas
- **CORS:** Origenes configurables via `ALLOWED_ORIGINS`
- **Errores:** Mensajes genericos, sin detalles internos
- **Aislamiento:** Cada usuario solo ve sus propias consultas

## Tests

```bash
# Ejecutar todos los tests
pytest tests/ -v

# Con coverage
pytest tests/ -v --cov=app
```

## Proximos pasos

- [ ] Endpoint de recordatorios de medicamentos (backend)
- [ ] Rate limiting por endpoint (SlowAPI)
- [ ] Refresh tokens
- [ ] Recuperacion de contrasena
- [ ] Migraciones con Alembic
