# MedAssist API — Backend

Backend de la app MedAssist, un asistente medico personal con autenticacion segura, consultas medicas con IA y recordatorios de medicamentos.

## Stack

| Componente | Tecnologia |
|---|---|
| Framework | FastAPI (Python 3.11+) |
| Base de datos | PostgreSQL 16 |
| ORM | SQLModel |
| Auth | JWT (python-jose) + Bcrypt |
| Validacion | Pydantic v2 |
| Tests | Pytest + httpx |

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
uvicorn app.main:app --reload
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
│   │   │   └── auth.py       # Endpoints de autenticacion
│   │   └── deps.py           # Dependencias (auth, db)
│   ├── core/
│   │   ├── config.py         # Variables de entorno
│   │   ├── database.py       # Conexion a PostgreSQL
│   │   └── security.py       # JWT + Bcrypt
│   ├── models/
│   │   └── user.py           # Modelos SQLModel + Pydantic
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

**Perfil:**
```bash
curl http://localhost:8000/api/v1/auth/me \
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

## Seguridad

- **Hashing:** Bcrypt con 12 rounds
- **Tokens:** JWT con expiracion de 24 horas
- **CORS:** Origenes configurables via `ALLOWED_ORIGINS`
- **Errores:** Mensajes genericos, sin detalles internos

## Tests

```bash
# Ejecutar todos los tests
pytest tests/test_auth.py -v

# Con coverage
pytest tests/test_auth.py -v --cov=app
```

## Proximos pasos

- [ ] Endpoint de consulta medica con IA
- [ ] Endpoint de recordatorios de medicamentos
- [ ] Rate limiting por endpoint
- [ ] Refresh tokens
- [ ] Recuperacion de contrasena
