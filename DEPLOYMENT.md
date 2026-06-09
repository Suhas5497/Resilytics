# Resilytics Deployment Guide

## Railway Environment Variables

### Frontend Service Variables (set in Railway dashboard)
VITE_API_BASE_URL=https://resilytics-backend-production.up.railway.app

### Backend Service Variables (set in Railway dashboard)
DATABASE_URL=<reference from Postgres service in Railway>
REDIS_URL=<reference from Redis service in Railway>
ALLOWED_ORIGINS=https://<your-frontend-domain>.up.railway.app,https://resilytics.in

## Local Development Setup
1. Frontend: create .env.local with VITE_API_BASE_URL=http://localhost:8001
2. Backend: create .env with DATABASE_URL=postgresql://localhost:5432/resilytics
3. Run backend: uvicorn main:app --reload --port 8001
4. Run frontend: npm run dev

## Important Notes
- Never commit .env.local or .env.production to GitHub
- Always set VITE_API_BASE_URL in Railway frontend service variables
- Backend URL: https://resilytics-backend-production.up.railway.app
