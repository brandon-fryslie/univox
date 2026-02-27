# Multi-stage build for optimal image size
FROM node:22-slim AS base

###############################
# Dependencies (all deps including dev)
###############################
FROM base AS deps
WORKDIR /app
# Copy package files
COPY package.json package-lock.json ./
# Install all dependencies (production + dev)
RUN npm ci && npm cache clean --force

###############################
# Development stage
###############################
FROM base AS dev
WORKDIR /app
RUN apt-get update && apt-get install -y \
    curl \
    vim \
    ngrep \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deps /app/node_modules ./node_modules
COPY package.json package-lock.json ./
# Source will be mounted via volume
ENV NODE_ENV=development
ENV NEXT_TELEMETRY_DISABLED=1
# CMD removed - defined in docker-compose.yml
#CMD ["npm", "run", "dev"]

###############################
# Test stage (for CI/CD)
###############################
FROM base AS test
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# CMD removed - defined in docker-compose.yml
#RUN npm run test  # ← Runs tests during build

###############################
# Builder stage for production
###############################
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
ENV NODE_ENV=production
# CMD removed - defined in docker-compose.yml
#RUN npm run build

###############################
# Production runner (Next.js Server)
###############################
FROM base AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
RUN apt-get update && apt-get install -y \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*
# Security: non-root user
RUN addgroup --system --gid 1001 nodejs && \
    adduser --system --uid 1001 nextjs
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

# ✅ SAFE HERE: Production dependencies only + security hardening
RUN npm ci --omit=dev --ignore-scripts \
    && npm cache clean --force  # Optional: shrink image further
    
USER nextjs

ENV PORT=3000
ENV HOSTNAME="0.0.0.0"
# CMD removed - defined in docker-compose.yml
#CMD ["node", "server.js"]