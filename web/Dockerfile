FROM node:20-alpine
WORKDIR /app

# Copy manifest(s) first for better layer caching
COPY package.json package-lock.json* ./

# Install deps. If there's a lockfile, use npm ci; else fall back to npm install
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

# Now copy the rest of the app
COPY . .

EXPOSE 5173
CMD ["npm","run","dev","--","--host","0.0.0.0"]

