# Resilytics

Resilytics is a Decision Intelligence platform that transforms raw business data into actionable strategic insights using a structured pipeline of ingestion, modeling, simulation, and decision analysis.

The system is designed to help founders, analysts, and executives understand business health, identify risk drivers, simulate scenarios, and make better decisions.

---

## Demo Preview

Demo Video:https://drive.google.com/file/d/1vxAe692qf56R729f54DHMTx1ZgMvfiDG/view?usp=sharing

The demo covers:

* onboarding and data upload
* dataset validation and modeling
* Business Health overview
* Risk Drivers analysis
* Shock Simulation
* Decision Scenarios
* executive reporting

---

## Product Overview

Resilytics follows a structured decision workflow:

Data → Insight → Risk Drivers → Simulation → Decision

Core modules:

* Business Health
  Executive-level summary of company performance and structural stability

* Risk Drivers
  Identification of key factors impacting performance and risk

* Shock Simulator
  Simulation of external shocks and downside scenarios

* Decision Scenarios
  Strategy comparison and outcome modeling

* Reports
  Boardroom-ready summaries and decision outputs

---

## Architecture Overview

Resilytics is built as a modular monolith with clear service boundaries.

Backend:

* FastAPI for API layer
* PostgreSQL for transactional storage
* Redis for queue and caching
* RQ workers for async processing
* DuckDB for analytical workloads

Frontend:

* React with TypeScript
* Vite build system
* React Router for navigation
* React Query for data fetching

Core services:

* ingestion pipeline
* canonical schema mapping
* warehouse service
* simulation engine
* async job orchestration

---

## Key Features

* Structured data ingestion with validation and schema detection
* Dataset versioning with full transparency and rejection tracking
* Multi-tenant architecture with tenant-safe query enforcement
* Monte Carlo simulation and forecasting engine
* Async job execution for heavy workloads
* Decision-focused UI (Decision OS)
* Exportable executive reports

---

## Data Pipeline

Resilytics processes data through the following stages:

1. Upload or connect data source
2. Schema detection and mapping
3. Canonical transformation
4. Modeling and feature generation
5. Warehouse sync
6. Decision intelligence generation

The system provides:

* ingestion stage counts
* rejection reasons
* modeling coverage metrics
* trust status indicators

---

## Project Structure

backend/

* api/
* services/
* models/
* workers/
* warehouse/
* ingestion/

frontend/

* src/
* components/
* pages/
* app/

infrastructure/

* docker-compose
* environment configuration

---

## Getting Started

### Prerequisites

* Python 3.10+
* Node.js 18+
* PostgreSQL
* Redis

---

### Backend Setup

cd backend

pip install -r requirements.txt

alembic upgrade head

uvicorn app.main:app --reload

---

### Worker

rq worker

---

### Frontend Setup

cd frontend

npm install

npm run dev

---

## Environment Variables

Configure the following:

DATABASE_URL=your_postgres_url
REDIS_URL=your_redis_url

Additional variables may be required depending on environment setup.

---

## Running with Docker

docker-compose up --build

This will start:

* API server
* PostgreSQL
* Redis
* workers

---

## Testing

Backend tests:

pytest

Frontend checks:

npm run lint
npm run build

---

## Current Status

Resilytics is a production-ready startup beta with:

* stable ingestion pipeline
* async job execution
* simulation engine
* decision-oriented UI

Ongoing improvements focus on:

* ingestion scalability
* performance optimization
* operational observability
* production hardening

---

## Roadmap

* streaming ingestion for large datasets
* improved warehouse scalability
* enhanced observability and monitoring
* frontend performance optimization
* expanded simulation governance

---

## Use Cases

* business performance analysis
* risk identification
* scenario planning
* strategic decision support
* executive reporting

---
