---
title: CLI Reference
description: Complete command reference for the nestapi v3.0.1 developer CLI.
---

Both `nestapi` and `nestapi-framework` entrypoints invoke the same Typer + Rich CLI.

## Project & Server Commands

| Command | Description |
|---|---|
| `nestapi --version` | Print installed `nestapi-framework` version (`3.0.1`) |
| `nestapi new <name> [--dir PATH] [--db sqlite\|postgres\|mysql] [--skip-install]` | Scaffold a complete hybrid `src/` project with unified `PrismaService` |
| `nestapi dev [--host 127.0.0.1] [--port 8000] [--reload/--no-reload]` | Launch Uvicorn dev server with auto-reload |
| `nestapi build` | Build wheel and sdist via `python -m build` |
| `nestapi routes [--target main:nest_app]` | Display Rich table of all registered HTTP, SSE, and WebSocket routes & guards |
| `nestapi doctor` | Diagnose Python version, `.env`, `prisma/schema.prisma`, and project layout |
| `nestapi run <command> [args...] [--target main:nest_app]` | Execute a DI-managed `@Command` inside the application lifespan |
| `nestapi shell [--eval "..."] [--target main:nest_app]` | Boot the NestAPI DI container into an interactive Python REPL |

## Code Generators (`nestapi generate` / `nestapi g`)

| Command | Description |
|---|---|
| `nestapi g app <name>` | Create a domain app under `src/apps/<name>/` and auto-register in `src/app.py` |
| `nestapi g resource <name> --crud [--fields "title:str price:float"] [--sync-prisma/--no-sync-prisma]` | Generate full CRUD app + typed DTOs + append Prisma model to `prisma/schema.prisma` |
| `nestapi g from-schema [--schema prisma/schema.prisma] [--model Name]` | Reverse-scaffold NestAPI CRUD apps directly from `prisma/schema.prisma` models |
| `nestapi g module <name>` | Generate a standalone NestJS-style module |
| `nestapi g controller <name\|app/name>` | Generate a controller file |
| `nestapi g service <name\|app/name>` | Generate an injectable service file |
| `nestapi g guard <name>` | Generate a `CanActivate` guard under `src/common/guards/` |
| `nestapi g middleware <name>` | Generate a `NestMiddleware` under `src/common/middleware/` |
| `nestapi g interceptor <name>` | Generate an `Interceptor` under `src/common/interceptors/` |
| `nestapi g pipe <name>` | Generate a `PipeTransform` under `src/common/pipes/` |
| `nestapi g filter <name>` | Generate an `ExceptionFilter` under `src/common/filters/` |

## Database Commands (`nestapi db`)

| Command | Description |
|---|---|
| `nestapi db generate` | Run `prisma generate` |
| `nestapi db migrate` | Run `prisma migrate dev` |
| `nestapi db push` | Run `prisma db push` |
| `nestapi db studio` | Launch `prisma studio` |
| `nestapi db seed [--file prisma/seed.py]` | Execute a seed script inside the NestAPI DI container |
