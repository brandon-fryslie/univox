# Use Node.js Slim image (Debian-based)
FROM node:18-slim

WORKDIR /app

# ✅ INSTALL MAINTENANCE TOOLS
RUN apt-get update && apt-get install -y \
    curl \
    vim \
    net-tools \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies first (for better caching)
COPY package.json package-lock.json* ./
RUN npm install

# Copy the rest of the app
COPY . .

# Build the Next.js app
RUN npm run build

# Start the app
CMD ["npm", "start"]